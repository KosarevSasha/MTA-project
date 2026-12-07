import tempfile
import unittest
from pathlib import Path
from engineering.test_runner.result_collector import collect, junit, EvidenceError
from engineering.test_runner.result_validator import validate


class ResultTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.job = {"checks":["pytest"],"acceptance":{"expected_tests":2,"max_failures":0,"max_errors":0,"max_skipped":0}}
        self.execution = {"pytest":{"status":"PASSED","steps":[{"status":"COMPLETED","exit_code":0,"log":"pytest-1.log"}]}}
        (self.root/"pytest-1.log").write_text("test log")
        self.xml()

    def xml(self, cases='<testcase name="a"/><testcase name="b"/>', tests=2, failures=0, errors=0, skipped=0):
        (self.root/"pytest.xml").write_text(f'<testsuites><testsuite tests="{tests}" failures="{failures}" errors="{errors}" skipped="{skipped}">{cases}</testsuite></testsuites>')

    def result(self):
        return validate(self.job,collect(self.job,self.execution,self.root),self.root)

    def test_pass(self):
        self.assertEqual(self.result()["status"],"PASSED")

    def test_minimum(self):
        a=self.job["acceptance"]
        a["min_tests"]=a.pop("expected_tests")-1
        self.assertEqual(self.result()["status"],"PASSED")

    def test_exact_mismatch(self):
        self.job["acceptance"]["expected_tests"]=3
        self.assertEqual(self.result()["status"],"FAILED")

    def test_failure(self):
        self.xml('<testcase name="a"><failure/></testcase><testcase name="b"/>',failures=1)
        self.execution["pytest"]["status"]="FAILED"
        self.execution["pytest"]["steps"][0]["exit_code"]=1
        self.assertEqual(self.result()["status"],"FAILED")

    def test_skipped(self):
        self.xml('<testcase name="a"><skipped/></testcase><testcase name="b"/>',skipped=1)
        self.assertEqual(self.result()["status"],"FAILED")

    def test_missing_xml(self):
        (self.root/"pytest.xml").unlink()
        self.assertEqual(self.result()["status"],"ERROR")

    def test_missing_log(self):
        (self.root/"pytest-1.log").unlink()
        self.assertEqual(self.result()["status"],"ERROR")

    def test_malformed_xml(self):
        (self.root/"pytest.xml").write_text("<bad")
        self.assertEqual(self.result()["status"],"ERROR")

    def test_counter_mismatch(self):
        self.xml(tests=3)
        self.assertEqual(self.result()["status"],"ERROR")

    def test_forged_counts(self):
        self.xml('<testcase name="a"><failure/></testcase><testcase name="b"/>')
        self.assertEqual(self.result()["status"],"ERROR")

    def test_inconsistent_exit(self):
        self.execution["pytest"]["steps"][0]["exit_code"]=1
        self.assertEqual(self.result()["status"],"ERROR")

    def test_missing_check(self):
        self.execution={}
        self.assertEqual(self.result()["status"],"ERROR")

    def test_not_run(self):
        # A known non-launch must match TestExecutor's terminal record.
        (self.root/"pytest-1.log").unlink()
        (self.root/"pytest.xml").unlink()
        self.execution={"pytest":{"status":"NOT_RUN","reason":"deadline exhausted","steps":[]}}
        r=self.result()
        self.assertEqual(r["status"],"ERROR")
        self.assertEqual(r["checks"]["pytest"],"NOT_RUN")

    def test_not_run_missing_reason(self):
        (self.root/"pytest-1.log").unlink()
        (self.root/"pytest.xml").unlink()
        self.execution={"pytest":{"status":"NOT_RUN","steps":[]}}
        r=self.result()
        self.assertEqual(r["status"],"ERROR")
        self.assertEqual(r["checks"]["pytest"],"ERROR")
        self.assertIn("pytest: unconfirmed non-execution",r["issues"])

    def test_not_run_contradictory_execution(self):
        self.execution["pytest"].update(status="NOT_RUN",reason="deadline exhausted")
        r=self.result()
        self.assertEqual(r["status"],"ERROR")
        self.assertEqual(r["checks"]["pytest"],"ERROR")
        self.assertIn("pytest: unconfirmed non-execution",r["issues"])

    def test_modified_evidence(self):
        facts=collect(self.job,self.execution,self.root)
        (self.root/"pytest-1.log").write_text("changed")
        self.assertEqual(validate(self.job,facts,self.root)["status"],"ERROR")

    def test_doctype(self):
        (self.root/"pytest.xml").write_text('<!DOCTYPE x [<!ENTITY x "x">]><testsuites/>')
        with self.assertRaises(EvidenceError):
            junit(self.root)

    def test_wheel_incomplete(self):
        self.job={"checks":["wheel_smoke"]}
        self.execution={"wheel_smoke":{"status":"PASSED","steps":[{"status":"COMPLETED","exit_code":0,"log":"wheel_smoke-1.log"}]}}
        (self.root/"wheel_smoke-1.log").write_text("build")
        self.assertEqual(self.result()["status"],"ERROR")

    def test_mixed_failure_and_missing(self):
        self.job["checks"].append("ruff")
        self.xml('<testcase name="a"><failure/></testcase><testcase name="b"/>',failures=1)
        self.execution["pytest"]["status"]="FAILED"
        self.execution["pytest"]["steps"][0]["exit_code"]=1
        r=self.result()
        self.assertEqual(r["status"],"ERROR")
        self.assertEqual(r["checks"]["pytest"],"FAILED")
