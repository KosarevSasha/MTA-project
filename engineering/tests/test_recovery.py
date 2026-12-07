import hashlib
import io
import json
import unittest
import zipfile
from engineering.test_runner.recovery import parse_recovery,read_plan,plan_envelope,original_valid,recover_records
from engineering.test_runner.report_manager import plan_digest

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.plan={"plan_version":1,"test_id":"X","runner_commit":"a"*40,"target_commit":"b"*40,"jobs":[{"job_id":"X-J01","os":"ubuntu-26.04","http_schema":6,"checks":["ruff"]}]}
        self.r={"version":1,"run_id":12,"run_attempt":1,"runner_commit":"a"*40,"plan_sha256":plan_digest(self.plan),"cancellation":None}
        self.original={"id":12,"run_attempt":1,"head_sha":"a"*40,"head_branch":"engineering/test-runner","workflow_id":8,"event":"push","status":"completed","conclusion":"cancelled"}
        self.jobs=[{"id":9,"name":"MTR X-J01","status":"completed","conclusion":"cancelled"}]
    def archive(self):
        f=io.BytesIO()
        with zipfile.ZipFile(f,"w") as z:
            z.writestr("mtr-plan.json",json.dumps(plan_envelope(self.plan,12,1)))
        raw=f.getvalue()
        return {"id":22,"digest":"sha256:"+hashlib.sha256(raw).hexdigest()},raw
    def test_request(self):
        self.assertEqual(parse_recovery(json.dumps(self.r)),self.r)
    def test_invalid_request(self):
        for change in ({"run_id":True},{"plan_sha256":"x"},{"extra":1},{"cancellation":{"reason":"","job_ids":[]}}):
            with self.assertRaises(ValueError):
                parse_recovery(json.dumps({**self.r,**change}))
    def test_duplicate_json(self):
        with self.assertRaises(ValueError):
            parse_recovery('{"version":1,"version":1}')
    def test_plan(self):
        a,b=self.archive()
        self.assertEqual(read_plan(self.r,a,b),self.plan)
    def test_corrupt_plan(self):
        a,b=self.archive()
        with self.assertRaises(ValueError):
            read_plan(self.r,a,b+b"x")
    def test_wrong_attempt(self):
        a,b=self.archive()
        with self.assertRaises(ValueError):
            read_plan({**self.r,"run_attempt":2},a,b)
    def test_original(self):
        self.assertTrue(original_valid(self.original,self.r,8))
        self.assertFalse(original_valid({**self.original,"status":"in_progress"},self.r,8))
        self.assertFalse(original_valid(self.original,self.r,9))
    def test_ambiguous_cancel(self):
        report=recover_records(self.plan,self.r,self.original,self.jobs,[],None)
        self.assertEqual(report["status"],"ERROR")
    def test_attested_cancel(self):
        r={**self.r,"cancellation":{"reason":"engineer stopped run","job_ids":["X-J01"]}}
        report=recover_records(self.plan,r,self.original,self.jobs,[],None)
        self.assertEqual(report["status"],"CANCELLED")
    def test_attestation_does_not_override_timeout(self):
        r={**self.r,"cancellation":{"reason":"engineer stopped run","job_ids":["X-J01"]}}
        report=recover_records(self.plan,r,self.original,[{**self.jobs[0],"conclusion":"timed_out"}],[],None)
        self.assertEqual(report["status"],"ERROR")
    def test_attestation_does_not_override_bad_evidence(self):
        r={**self.r,"cancellation":{"reason":"engineer stopped run","job_ids":["X-J01"]}}
        def bad(a,j):
            raise ValueError("corrupt")
        report=recover_records(self.plan,r,self.original,self.jobs,[{"name":"mtr-12-1-X-J01","id":3}],bad)
        self.assertEqual(report["status"],"ERROR")
