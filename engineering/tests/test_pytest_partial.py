import tempfile
import unittest
from pathlib import Path
from engineering.test_runner.result_collector import collect
from engineering.test_runner.result_validator import validate

class PartialPytestTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.job=dict(checks=["pytest"],test_set="CONCURRENT_CONFLICTS",repetitions=3,acceptance=dict(expected_tests=2,max_failures=0,max_errors=0,max_skipped=0))
        steps=[]
        for i in range(1,4):
            log=f"pytest-{i}.log"
            (self.root/log).write_text("run")
            cases='<testcase classname="suite" name="a"><failure/></testcase><testcase classname="suite" name="b"><failure/></testcase>' if i==1 else '<testcase name="a"/><testcase name="b"/>'
            (self.root/f"pytest-{i:03d}.xml").write_text(f'<testsuite tests="2" failures="{2 if i==1 else 0}" errors="0" skipped="0">{cases}</testsuite>')
            steps.append(dict(log=log,status="COMPLETED",exit_code=1 if i==1 else 0))
        self.raw={"pytest":dict(status="FAILED",steps=steps)}
    def test_partial_loss(self):
        facts=collect(self.job,self.raw,self.root)
        (self.root/"pytest-002.xml").unlink()
        r=validate(self.job,facts,self.root)
        self.assertEqual(r["status"],"ERROR")
        self.assertEqual([x["status"] for x in r["pytest_details"]],["FAILED","ERROR","PASSED"])
        self.assertEqual([x["name"] for x in r["pytest_details"][0]["cases"]],["a","b"])
    def test_missing_before_collection(self):
        (self.root/"pytest-002.xml").unlink()
        facts=collect(self.job,self.raw,self.root)
        self.assertIsNone(facts["pytest_iterations"][1])
        self.assertEqual(len(facts["pytest_iterations"]),3)
        r=validate(self.job,facts,self.root)
        self.assertEqual([x["status"] for x in r["pytest_details"]],["FAILED","ERROR","PASSED"])
    def test_corrupted_failure_xml_not_confirmed(self):
        facts=collect(self.job,self.raw,self.root)
        (self.root/"pytest-001.xml").write_text("corrupt")
        r=validate(self.job,facts,self.root)
        self.assertEqual(r["pytest_details"][0]["cases"],[])
        self.assertEqual(r["status"],"ERROR")
    def test_lost_command_log_retains_verified_xml(self):
        facts=collect(self.job,self.raw,self.root)
        (self.root/"pytest-1.log").unlink()
        r=validate(self.job,facts,self.root)
        self.assertEqual(r["pytest_details"][0]["status"],"ERROR")
        self.assertEqual(len(r["pytest_details"][0]["cases"]),2)
