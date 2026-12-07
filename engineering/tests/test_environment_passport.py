import json
import tempfile
import unittest
from pathlib import Path
from engineering.test_runner.environment_passport import REQUIRED, validate_passport, read_passport

class PassportTests(unittest.TestCase):
    def setUp(self):
        self.job=dict(os="ubuntu-26.04",python_version="3.14.10",uv_version="0.13.13",job_id="T-J01")
        self.p=dict(python="3.14.10",os="Linux",os_version="Ubuntu 26.04",os_build="build",os_release="kernel",architecture="x86_64",sqlite="3.54.1",ruff="0.15.0",ty="0.0.40",pytest="9.1.1",uv="uv 0.13.13",lock_sha256="c"*64,runner_commit="a"*40,target_commit="b"*40,job_id="T-J01",windows_version=[])
    def validate(self,p):
        return validate_passport(p,self.job,"a"*40,"b"*40)
    def test_complete(self):
        self.assertEqual(self.validate(self.p),self.p)
    def test_every_required_field(self):
        for k in REQUIRED:
            with self.subTest(field=k):
                p=dict(self.p)
                del p[k]
                with self.assertRaises(ValueError): self.validate(p)
    def test_wrong_identity(self):
        for k,v in (("runner_commit","d"*40),("target_commit","d"*40),("job_id","other"),("python","3.12.0"),("uv","uv 0.1.0"),("os","Windows"),("lock_sha256","bad")):
            with self.subTest(field=k),self.assertRaises(ValueError):
                self.validate(dict(self.p,**{k:v}))
    def test_windows(self):
        self.job["os"]="windows-2025"
        p=dict(self.p,os="Windows",windows_version=["2025","10.0.26100","",""])
        self.assertEqual(self.validate(p),p)
        with self.assertRaises(ValueError): self.validate(dict(p,windows_version=[]))
    def test_independent_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            result=dict(environment=self.p,runner_commit="a"*40,target_commit="b"*40)
            with self.assertRaises(ValueError): read_passport(root,result,self.job)
            (root/"environment.json").write_text(json.dumps(self.p))
            (root/"setup-versions.log").write_text(json.dumps(self.p))
            for key,name in (("uv","uv"),("runner_commit","runner-sha"),("target_commit","target-sha")):
                (root/f"setup-{name}.log").write_text(self.p[key])
            self.assertEqual(read_passport(root,result,self.job),self.p)
            (root/"setup-versions.log").write_text(json.dumps(dict(self.p,lock_sha256="d"*64)))
            with self.assertRaises(ValueError): read_passport(root,result,self.job)
