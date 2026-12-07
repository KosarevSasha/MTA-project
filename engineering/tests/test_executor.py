import os
import sys
import tempfile
import unittest
from pathlib import Path
from engineering.test_runner.test_executor import Deadline, run_command, classify, commands, execute
from engineering.test_runner.environment_manager import private_env, prepare, EnvironmentError


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.job = {"checks":["ruff","ty","pytest"],"http_schema":6}

    def test_command_catalog(self):
        self.assertEqual([x[0] for x in commands(self.job,"uv",self.root)],["ruff","ty","pytest"])
        self.assertIn("--http-schema=6",commands(self.job,"uv",self.root)[2][1][0])
        with self.assertRaises(ValueError):
            commands({"checks":["shell"],"http_schema":6},"uv",self.root)

    def test_exit_and_log(self):
        r=run_command([sys.executable,"-c","print('marker'); raise SystemExit(1)"],self.root,
                      os.environ,self.root/"out.log",Deadline(5))
        self.assertEqual(classify("pytest",r),"FAILED")
        self.assertIn("marker",(self.root/"out.log").read_text())

    def test_timeout(self):
        r=run_command([sys.executable,"-c","import time; time.sleep(2)"],self.root,
                      os.environ,self.root/"out.log",Deadline(.1))
        self.assertEqual(r["status"],"ERROR")
        self.assertEqual(r["reason"],"timeout")

    def test_missing_executable(self):
        r=run_command([str(self.root/"missing")],self.root,os.environ,self.root/"out.log",Deadline(5))
        self.assertEqual(classify("ruff",r),"ERROR")

    def test_continues_after_failure(self):
        codes=iter([1,0,2])
        def fake(*args):
            return {"status":"COMPLETED","exit_code":next(codes)}
        r=execute(self.job,"uv",self.root,self.root,{},Deadline(5),fake)
        self.assertEqual([r[k]["status"] for k in self.job["checks"]],["FAILED","PASSED","ERROR"])

    def test_wheel_build_failure(self):
        r=execute({"checks":["wheel_smoke"],"http_schema":None},"uv",self.root,self.root,{},Deadline(5),
                  lambda *args: {"status":"COMPLETED","exit_code":1})
        self.assertEqual(r["wheel_smoke"]["status"],"ERROR")

    def test_wheel_missing(self):
        r=execute({"checks":["wheel_smoke"],"http_schema":None},"uv",self.root,self.root,{},Deadline(5),
                  lambda *args: {"status":"COMPLETED","exit_code":0})
        self.assertEqual(r["wheel_smoke"]["status"],"ERROR")

    def test_private_environment(self):
        env=private_env({"PATH":"test","MTA_DB_PATH":"prod","GITHUB_TOKEN":"secret","PYTHONPATH":"bad"},self.root)
        self.assertEqual(env["PATH"],"test")
        for k in ("MTA_DB_PATH","GITHUB_TOKEN","PYTHONPATH"):
            self.assertNotIn(k,env)

    def test_overlap_rejected(self):
        with self.assertRaises(EnvironmentError):
            prepare({}, "a"*40,"b"*40,self.root,self.root,self.root/"out",sys.executable,Deadline(5))
