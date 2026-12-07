import hashlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from engineering.test_runner import workflow_cli as cli
from engineering.test_runner.request_manager import RequestRejected, RegistrationError


class IntegrationBoundaryTests(unittest.TestCase):
    def archive(self, files):
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            for name,data in files:
                z.writestr(name,data)
        return b.getvalue()

    def verify(self, raw, digest=None):
        a={"id":123,"digest":digest or "sha256:"+hashlib.sha256(raw).hexdigest()}
        with patch.object(cli,"api",return_value=raw):
            return cli.verified_result(a,{})

    def test_digest_mismatch(self):
        with self.assertRaisesRegex(ValueError,"digest mismatch"):
            self.verify(self.archive([("result.json","{}")]),"sha256:"+"0"*64)

    def test_path_escape(self):
        with self.assertRaisesRegex(ValueError,"unsafe artifact"):
            self.verify(self.archive([("../escape","bad")]))

    def test_duplicate_member(self):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore",UserWarning)
            raw=self.archive([("result.json","{}"),("result.json","{}")])
        with self.assertRaisesRegex(ValueError,"unsafe artifact"):
            self.verify(raw)

    def test_missing_result(self):
        with self.assertRaises(FileNotFoundError):
            self.verify(self.archive([("log.txt","data")]))

    def test_error_evidence_retained(self):
        r=self.verify(self.archive([("result.json",'{"status":"ERROR","reason":"setup failed"}')]))
        self.assertEqual(r["reason"],"setup failed")
        self.assertTrue(r["artifact"]["verified"])

    def test_independent_validation_disagreement(self):
        raw=self.archive([("result.json",'{"status":"PASSED","facts":{},"validation":{}}')])
        with patch.object(cli,"validate",return_value={"status":"ERROR"}):
            with self.assertRaisesRegex(ValueError,"independent validation disagrees"):
                self.verify(raw)

    def test_preflight_reports(self):
        for exc,status in [(RequestRejected("bad request"),"REJECTED"),(RegistrationError("git failed"),"ERROR")]:
            with self.subTest(status=status), tempfile.TemporaryDirectory() as d:
                with patch.object(cli,"_planning",side_effect=exc), patch.object(cli.Path,"cwd",return_value=Path(d)), patch.dict(os.environ,{"GITHUB_RUN_ID":"12","GITHUB_RUN_ATTEMPT":"1","GITHUB_SHA":"a"*40,"MTR_BEFORE":"b"*40}):
                    with self.assertRaises(type(exc)):
                        cli.planning()
                r=json.loads((Path(d)/"mtr-preflight/preflight-12-1.json").read_text())
                self.assertEqual(r["status"],status)
                self.assertEqual(r["jobs"],[])
                self.assertIsNone(r["test_id"])
