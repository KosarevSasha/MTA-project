import copy
import tempfile
import unittest
from pathlib import Path
from test_request_manager import valid
from engineering.test_runner.test_planner import build_plan
from engineering.test_runner.report_manager import aggregate, plan_digest, save_report, canonical_bytes


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.plan = build_plan(valid(), "b"*40)
        self.results = []
        for i,j in enumerate(self.plan["jobs"]):
            self.results.append(dict(result_version=1,test_id=self.plan["test_id"],
                job_id=j["job_id"], runner_commit=self.plan["runner_commit"],
                target_commit=self.plan["target_commit"],plan_sha256=plan_digest(self.plan),
                run_id=123,run_attempt=1,os=j["os"],http_schema=j["http_schema"],status="PASSED",
                validation=dict(status="PASSED",checks=dict.fromkeys(j["checks"],"PASSED"),issues=[],
                                pytest=dict(tests=605,cases=605,passed=605,failures=0,errors=0,skipped=0)),
                artifact=dict(id=i+1,sha256="c"*64,verified=True)))

    def report(self, finished=True):
        return aggregate(self.plan,self.results,123,1,finished=finished)

    def test_pass(self):
        self.assertEqual(self.report()["status"],"PASSED")

    def test_pending(self):
        self.results.pop()
        self.assertEqual(self.report(False)["status"],"IN_PROGRESS")

    def test_missing(self):
        self.results.pop()
        self.assertEqual(self.report()["status"],"ERROR")

    def test_duplicate(self):
        self.results.append(copy.deepcopy(self.results[0]))
        self.assertEqual(self.report()["status"],"ERROR")

    def test_unexpected(self):
        self.results.append({"job_id":"unknown"})
        self.assertEqual(self.report()["status"],"ERROR")

    def test_identity(self):
        for key,value in [("target_commit","x"),("runner_commit","x"),("run_id",321),
                          ("run_attempt",2),("http_schema",8),("os","wrong"),("plan_sha256","x"),
                          ("test_id","wrong"),("result_version",True)]:
            with self.subTest(key=key):
                original=self.results[0][key]
                self.results[0][key]=value
                self.assertEqual(self.report()["status"],"ERROR")
                self.results[0][key]=original

    def fail_first(self):
        r=self.results[0]
        r["status"]=r["validation"]["status"]="FAILED"
        r["validation"]["checks"]["ruff"]="FAILED"

    def test_failed(self):
        self.fail_first()
        self.assertEqual(self.report()["status"],"FAILED")

    def test_mixed(self):
        self.fail_first()
        self.results.pop()
        r=self.report()
        self.assertEqual(r["status"],"ERROR")
        self.assertEqual(r["jobs"][0]["status"],"FAILED")

    def test_cancelled(self):
        self.results[0].update(status="CANCELLED",reason="runner cancelled")
        self.assertEqual(self.report()["status"],"CANCELLED")

    def test_failure_over_cancel(self):
        self.fail_first()
        self.results[1].update(status="CANCELLED",reason="runner cancelled")
        self.assertEqual(self.report()["status"],"FAILED")

    def test_error_reason(self):
        self.results[0].update(status="ERROR",reason="setup failed")
        self.assertEqual(self.report()["status"],"ERROR")

    def test_missing_artifact(self):
        self.results[0].pop("artifact")
        self.assertEqual(self.report()["status"],"ERROR")

    def test_unverified_artifact(self):
        self.results[0]["artifact"]["verified"]=False
        self.assertEqual(self.report()["status"],"ERROR")

    def test_reused_artifact(self):
        self.results[1]["artifact"]["id"]=1
        self.assertEqual(self.report()["status"],"ERROR")

    def test_incomplete_checks(self):
        self.results[0]["validation"]["checks"].pop("ruff")
        self.assertEqual(self.report()["status"],"ERROR")

    def test_counter_violation(self):
        self.results[0]["validation"]["pytest"].update(tests=604,cases=604,passed=604)
        self.assertEqual(self.report()["status"],"ERROR")

    def test_no_mutation(self):
        original=copy.deepcopy(self.results)
        self.report()["jobs"][0]["records"][0]["status"]="ERROR"
        self.assertEqual(original,self.results)

    def test_stable_report(self):
        self.assertEqual(canonical_bytes(self.report()),canonical_bytes(self.report()))

    def test_archive_exclusive(self):
        with tempfile.TemporaryDirectory() as d:
            r=self.report()
            p,digest=save_report(r,d)
            self.assertEqual(p.read_bytes(),canonical_bytes(r))
            self.assertEqual(len(digest),64)
            with self.assertRaises(FileExistsError):
                save_report(r,d)
            self.assertEqual(p.read_bytes(),canonical_bytes(r))

    def test_pending_not_archived(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                save_report(self.report(False),d)
            self.assertEqual(list(Path(d).iterdir()),[])

    def test_contradictory_summary_rejected(self):
        self.results[0]["check_results"]={k:dict(status="PASSED",reason="supplied") for k in self.plan["jobs"][0]["checks"]}
        self.results[0]["check_results"]["ruff"]["status"]="FAILED"
        report=self.report()
        self.assertEqual(report["status"],"ERROR")

    def test_reused_artifact_check_results_unconfirmed(self):
        self.results[1]["artifact"]["id"]=1
        report=self.report()
        for row in report["jobs"][:2]:
            self.assertEqual(set(v["status"] for v in row["check_results"].values()),{"ERROR"})

    def test_prior_verified_failures_preserved(self):
        from engineering.test_runner.job_reconciliation import reconcile
        self.fail_first()
        prior=self.results[0]
        prior["validation"]["pytest_details"]=[dict(iteration=1,status="FAILED",reasons=["failure"],cases=[dict(name="confirmed_case",outcome="failure")])]
        identity={k:prior[k] for k in ("result_version","test_id","job_id","runner_commit","target_commit","plan_sha256","run_id","run_attempt","os","http_schema")}
        self.results[0]=reconcile(identity,self.plan["jobs"][0],[prior],[])[0]
        self.assertNotIn("validation",self.results[0])
        report=self.report()
        self.assertEqual(report["status"],"ERROR")
        self.assertTrue(any(v.get("testcase",{}).get("name")=="confirmed_case" for v in report["violations"]))
