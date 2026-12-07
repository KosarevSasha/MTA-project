import json
import tempfile
import unittest
from pathlib import Path
from test_request_manager import valid
from engineering.test_runner.request_manager import parse_request, RequestRejected
from engineering.test_runner.test_planner import build_plan
from engineering.test_runner.test_executor import commands
from engineering.test_runner.result_collector import collect
from engineering.test_runner.result_validator import validate


def special(profile="QUICK",test_set="EVENT_IDENTIFIERS"):
    r=valid()
    r.update(profile=profile,level="L1",environments=["ubuntu-26.04"],schemas=[6],
             checks=["ruff","ty","pytest"],test_set=test_set)
    if profile=="CONCURRENCY":
        r.update(checks=["pytest"],repetitions=2)
        r["acceptance"]["expected_tests"]=2
    if profile=="MIGRATION":
        r.update(level="L2",checks=["pytest","wheel_smoke"])
    return r


class ProfileTests(unittest.TestCase):
    def plan(self,r):
        return build_plan(r,"b"*40)["jobs"][0]
    def test_quick(self):
        j=self.plan(special())
        self.assertIn("tests/test_event_identifiers.py",commands(j,"uv",Path("."))[2][1][0])
    def test_migration(self):
        j=self.plan(special("MIGRATION","MIGRATION_SUITE"))
        argv=commands(j,"uv",Path("."))[0][1][0]
        self.assertIn("tests/test_migration_failures.py",argv)
        self.assertIn("tests/test_migrations.py",argv)
    def test_concurrency(self):
        j=self.plan(special("CONCURRENCY","CONCURRENT_CONFLICTS"))
        cmds=commands(j,"uv",Path("."))[0][1]
        self.assertEqual(len(cmds),2)
        self.assertIn("--junitxml=pytest-001.xml",cmds[0])
        self.assertIn("--junitxml=pytest-002.xml",cmds[1])
    def test_invalid_selection(self):
        for key in ("../tests","-k","UNKNOWN"):
            with self.subTest(key=key),self.assertRaises(RequestRejected):
                self.plan(special(test_set=key))
    def test_invalid_repeats(self):
        for n in (0,101,True):
            r=special("CONCURRENCY","CONCURRENT_CONFLICTS")
            r["repetitions"]=n
            with self.subTest(n=n),self.assertRaises(RequestRejected):
                self.plan(r)
    def test_no_release_shortcut(self):
        r=valid()
        r["test_set"]="EVENT_IDENTIFIERS"
        with self.assertRaises(RequestRejected):
            self.plan(r)
    def test_concurrency_exact(self):
        r=special("CONCURRENCY","CONCURRENT_CONFLICTS")
        r["acceptance"]["expected_tests"]=1
        with self.assertRaises(RequestRejected):
            self.plan(r)
    def test_repeat_evidence(self):
        job=self.plan(special("CONCURRENCY","CONCURRENT_CONFLICTS"))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            steps=[]
            for i in (1,2):
                name=f"pytest-{i}.log"
                (root/name).write_text("ok")
                (root/f"pytest-{i:03d}.xml").write_text('<testsuite tests="2" failures="0" errors="0" skipped="0"><testcase name="a"/><testcase name="b"/></testsuite>')
                steps.append(dict(log=name,status="COMPLETED",exit_code=0))
            raw={"pytest":{"status":"PASSED","steps":steps}}
            facts=collect(job,raw,root)
            self.assertEqual(validate(job,facts,root)["status"],"PASSED")
            self.assertEqual(facts["pytest"]["tests"],4)
            (root/"pytest-002.xml").unlink()
            self.assertEqual(validate(job,facts,root)["status"],"ERROR")
    def test_repeat_count_not_just_sum(self):
        job=self.plan(special("CONCURRENCY","CONCURRENT_CONFLICTS"))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            steps=[]
            for i,n in ((1,1),(2,3)):
                name=f"pytest-{i}.log"
                (root/name).write_text("ok")
                (root/f"pytest-{i:03d}.xml").write_text(f'<testsuite tests="{n}" failures="0" errors="0" skipped="0">'+ '<testcase name="x"/>'*n +'</testsuite>')
                steps.append(dict(log=name,status="COMPLETED",exit_code=0))
            facts=collect(job,{"pytest":{"status":"PASSED","steps":steps}},root)
            self.assertEqual(validate(job,facts,root)["status"],"FAILED")
