import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from engineering.test_runner.archive_report import verify_archive, prepare_archive


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.name="X-run-12-attempt-1.json"
        self.data=b'{"report_version":1,"test_id":"X","run_id":12,"run_attempt":1,"finished":true,"status":"PASSED"}\n'
    def pack(self,name=None,data=None,extra=False):
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            z.writestr(name or self.name,self.data if data is None else data)
            if extra:
                z.writestr("extra.txt","extra")
        return b.getvalue()
    def verify(self,raw,report=None,run=12):
        return verify_archive(raw,hashlib.sha256(raw).hexdigest(),
                              report or hashlib.sha256(self.data).hexdigest(),run,1)
    def test_exact_bytes(self):
        self.assertEqual(self.verify(self.pack()),(self.name,self.data))
    def test_archive_digest(self):
        with self.assertRaisesRegex(ValueError,"archive size or digest"):
            verify_archive(self.pack(),"0"*64,hashlib.sha256(self.data).hexdigest(),12,1)
    def test_report_digest(self):
        with self.assertRaisesRegex(ValueError,"report digest"):
            self.verify(self.pack(),"0"*64)
    def test_escape(self):
        with self.assertRaisesRegex(ValueError,"unsafe"):
            self.verify(self.pack("../"+self.name))
    def test_extra_member(self):
        with self.assertRaisesRegex(ValueError,"exactly one"):
            self.verify(self.pack(extra=True))
    def test_wrong_identity(self):
        with self.assertRaisesRegex(ValueError,"identity"):
            self.verify(self.pack(),run=13)
    def test_wrong_filename(self):
        with self.assertRaisesRegex(ValueError,"filename"):
            self.verify(self.pack("Y.json"))
    def test_pending(self):
        data=self.data.replace(b'"finished":true',b'"finished":false')
        with self.assertRaisesRegex(ValueError,"terminal"):
            self.verify(self.pack(data=data),hashlib.sha256(data).hexdigest())
    def test_preflight(self):
        self.data=b'{"report_version":1,"test_id":null,"run_id":12,"run_attempt":1,"finished":true,"status":"REJECTED","phase":"VALIDATING","jobs":[]}\n'
        self.name="preflight-12-1.json"
        self.assertEqual(self.verify(self.pack()),(self.name,self.data))
    def test_atomic_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            source=root/"archive.zip"
            raw=self.pack()
            source.write_bytes(raw)
            args=(source,root/"reports",hashlib.sha256(raw).hexdigest(),hashlib.sha256(self.data).hexdigest(),12,1)
            path,digest=prepare_archive(*args)
            self.assertEqual(path.read_bytes(),self.data)
            self.assertEqual(digest,hashlib.sha256(self.data).hexdigest())
            with self.assertRaises(FileExistsError):
                prepare_archive(*args)
            self.assertEqual(path.read_bytes(),self.data)
            self.assertEqual(list(path.parent.iterdir()),[path])
