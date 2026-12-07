import tempfile
import unittest
from pathlib import Path
from engineering.test_runner.result_collector import collect
from engineering.test_runner.result_validator import validate
from engineering.test_runner.report_manager import aggregate,plan_digest
from engineering.test_runner.job_reconciliation import reconcile

class ViolationTests(unittest.TestCase):
    def setUp(self):
        self.job=dict(job_id="X-J01",os="ubuntu-26.04",http_schema=None,checks=["ruff","ty"],acceptance={})
        self.plan=dict(plan_version=1,test_id="X",runner_commit="a"*40,target_commit="b"*40,jobs=[self.job])
    def test_independent_failures_and_damage(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            raw={}
            for name in self.job["checks"]:
                log=name+"-1.log"
                (root/log).write_text("confirmed violation "+name)
                raw[name]=dict(status="FAILED",steps=[dict(log=log,status="COMPLETED",exit_code=1)])
            facts=collect(self.job,raw,root)
            first=validate(self.job,facts,root)
            self.assertEqual(first["checks"],dict(ruff="FAILED",ty="FAILED"))
            (root/"ty-1.log").write_text("damaged")
            second=validate(self.job,facts,root)
            self.assertEqual(second["checks"],dict(ruff="FAILED",ty="ERROR"))
            self.assertEqual(second["status"],"ERROR")
            identity=dict(result_version=1,test_id="X",job_id="X-J01",runner_commit="a"*40,target_commit="b"*40,plan_sha256=plan_digest(self.plan),run_id=1,run_attempt=1,os=self.job["os"],http_schema=None)
            r={**identity,"status":"ERROR","reason":"damaged evidence","validation":second,"worker_validation":first,"artifact":{"id":1,"sha256":"c"*64,"verified":True}}
            rows=reconcile(identity,self.job,[r],[dict(id=1,name="MTR X-J01",status="completed",conclusion="success")])
            report=aggregate(self.plan,rows,1,1,finished=True)
            self.assertEqual(report["status"],"ERROR")
            self.assertIn(("ruff","FAILED"),[(x["check"],x["status"]) for x in report["violations"]])
            self.assertIn(("ty","ERROR"),[(x["check"],x["status"]) for x in report["violations"]])
            self.assertEqual(report["jobs"][0]["records"][0]["worker_validation"],first)
    def test_missing_log_preserves_other_failure(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            raw={}
            for name in self.job["checks"]:
                log=name+"-1.log"
                (root/log).write_text("failure")
                raw[name]=dict(status="FAILED",steps=[dict(log=log,status="COMPLETED",exit_code=1)])
            facts=collect(self.job,raw,root)
            (root/"ty-1.log").unlink()
            self.assertEqual(validate(self.job,facts,root)["checks"],dict(ruff="FAILED",ty="ERROR"))
