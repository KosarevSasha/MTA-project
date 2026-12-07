import unittest
from engineering.test_runner.job_reconciliation import reconcile


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.identity={"job_id":"X-J01","test_id":"X"}
        self.job={"job_id":"X-J01","checks":["ruff","pytest"]}
        self.meta={"id":123,"name":"MTR X-J01","status":"completed","conclusion":"success"}
        self.good={**self.identity,"status":"PASSED"}
    def run_case(self, conclusion, records):
        return reconcile(self.identity,self.job,records,[{**self.meta,"conclusion":conclusion}])[0]
    def test_success(self):
        self.assertEqual(self.run_case("success",[self.good])["status"],"PASSED")
    def test_missing(self):
        self.assertEqual(self.run_case("success",[])["status"],"ERROR")
    def test_cancelled(self):
        self.assertEqual(self.run_case("cancelled",[])["status"],"CANCELLED")
    def test_cancelled_after_pass(self):
        r=self.run_case("cancelled",[self.good])
        self.assertEqual(r["status"],"CANCELLED")
        self.assertEqual(r["prior_records"],[self.good])
    def test_cancelled_after_failure(self):
        self.assertEqual(self.run_case("cancelled",[{**self.good,"status":"FAILED"}])["status"],"FAILED")
    def test_cancelled_with_error(self):
        self.assertEqual(self.run_case("cancelled",[{**self.good,"status":"ERROR"}])["status"],"ERROR")
    def test_timeout(self):
        r=self.run_case("timed_out",[])
        self.assertEqual(r["status"],"ERROR")
        self.assertIn("timed_out",r["reason"])
    def test_failure_after_pass(self):
        r=self.run_case("failure",[self.good])
        self.assertEqual(r["status"],"ERROR")
        self.assertEqual(r["prior_records"],[self.good])
    def test_skipped(self):
        self.assertEqual(self.run_case("skipped",[])["status"],"ERROR")
    def test_duplicate(self):
        self.assertEqual(self.run_case("success",[self.good,self.good])["status"],"ERROR")
    def test_missing_metadata(self):
        self.assertEqual(reconcile(self.identity,self.job,[self.good],[])[0]["status"],"ERROR")
    def test_nonterminal(self):
        self.assertEqual(reconcile(self.identity,self.job,[self.good],[{**self.meta,"status":"in_progress"}])[0]["status"],"ERROR")
    def test_duplicate_metadata(self):
        self.assertEqual(reconcile(self.identity,self.job,[self.good],[self.meta,self.meta])[0]["status"],"ERROR")
    def test_contradictory_cancel(self):
        self.assertEqual(self.run_case("success",[{**self.good,"status":"CANCELLED"}])["status"],"ERROR")
