import unittest
from engineering.test_runner.check_status import check_summary
from engineering.test_runner.job_reconciliation import reconcile

class CheckStatusTests(unittest.TestCase):
    def setUp(self):
        self.job={"job_id":"X-J01","checks":["ruff","ty","pytest","wheel_smoke"]}
        self.identity={"job_id":"X-J01"}
        self.meta={"id":1,"name":"MTR X-J01","status":"completed","conclusion":"success"}
    def statuses(self,r):
        return {k:v["status"] for k,v in r.items()}
    def test_missing_is_error(self):
        self.assertEqual(set(self.statuses(check_summary(self.job,[])).values()),{"ERROR"})
    def test_skipped_is_not_run(self):
        r=reconcile(self.identity,self.job,[],[dict(self.meta,conclusion="skipped")])[0]
        self.assertEqual(set(self.statuses(r["check_results"]).values()),{"NOT_RUN"})
        self.assertEqual(r["status"],"ERROR")
    def test_cancelled_unknown(self):
        r=reconcile(self.identity,self.job,[],[dict(self.meta,conclusion="cancelled")])[0]
        self.assertEqual(set(self.statuses(r["check_results"]).values()),{"ERROR"})
    def test_verified_setup_failure(self):
        r={"status":"ERROR","execution_started":False,"artifact":{"verified":True}}
        self.assertEqual(set(self.statuses(check_summary(self.job,[r])).values()),{"NOT_RUN"})
    def test_unverified_setup_failure(self):
        r={"status":"ERROR","execution_started":False}
        self.assertEqual(set(self.statuses(check_summary(self.job,[r])).values()),{"ERROR"})
    def test_mixed_verified_timeout(self):
        states=dict(ruff="PASSED",ty="FAILED",pytest="ERROR",wheel_smoke="NOT_RUN")
        r={"status":"ERROR","artifact":{"verified":True},"validation":{"checks":states}}
        got=reconcile(self.identity,self.job,[r],[self.meta])[0]
        self.assertEqual(self.statuses(got["check_results"]),states)
    def test_duplicate_evidence(self):
        r={"status":"PASSED","artifact":{"verified":True},"validation":{"checks":{"ruff":"PASSED"}}}
        self.assertEqual(set(self.statuses(check_summary(self.job,[r,r])).values()),{"ERROR"})
    def test_skipped_with_contradictory_evidence(self):
        r={"status":"PASSED","artifact":{"verified":True},"validation":{"checks":{"ruff":"PASSED"}}}
        self.assertEqual(set(self.statuses(check_summary(self.job,[r],skipped=True)).values()),{"ERROR"})
