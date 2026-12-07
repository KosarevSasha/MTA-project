"""Offline archive preparation for an authorized engineering actor, never a worker.

Both expected digests must come from independently obtained GitHub metadata/logs.
No network, credential handling, Git commits or report reserialization.
"""
import argparse
import hashlib
import io
import json
import os
import re
import stat
import tempfile
import zipfile
from pathlib import Path

from engineering.test_runner.request_manager import unique_pairs, reject_constant
from engineering.test_runner.report_manager import positive_int, sha256


LIMIT=16*1024*1024


def verify_archive(raw, archive_sha256, report_sha256, run_id, attempt):
    if not sha256(archive_sha256) or not sha256(report_sha256):
        raise ValueError("two SHA-256 digests required")
    if not positive_int(run_id) or not positive_int(attempt):
        raise ValueError("invalid run identity")
    if len(raw)>LIMIT or hashlib.sha256(raw).hexdigest()!=archive_sha256:
        raise ValueError("archive size or digest mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries=z.infolist()
        if len(entries)!=1:
            raise ValueError("expected exactly one report member")
        e=entries[0]
        if (e.is_dir() or stat.S_ISLNK(e.external_attr>>16) or e.file_size>LIMIT
            or not re.fullmatch(r"[A-Za-z0-9._-]+\.json",e.filename)):
            raise ValueError("unsafe report member")
        data=z.read(e)
    if hashlib.sha256(data).hexdigest()!=report_sha256:
        raise ValueError("report digest mismatch")
    r=json.loads(data.decode("utf-8"),object_pairs_hook=unique_pairs,parse_constant=reject_constant)
    if (type(r) is not dict or type(r.get("report_version")) is not int
        or r["report_version"]!=1 or r.get("finished") is not True
        or type(r.get("run_id")) is not int or r["run_id"]!=run_id
        or type(r.get("run_attempt")) is not int or r["run_attempt"]!=attempt
        or r.get("status") not in ("PASSED","FAILED","ERROR","CANCELLED","REJECTED")):
        raise ValueError("invalid report identity or terminal state")
    ident=r.get("test_id")
    if ident is None:
        if r["status"] not in ("REJECTED","ERROR") or r.get("phase")!="VALIDATING" or r.get("jobs")!=[]:
            raise ValueError("invalid preflight report")
        expected=f"preflight-{run_id}-{attempt}.json"
    elif isinstance(ident,str) and re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,79}",ident):
        if r["status"]=="REJECTED":
            raise ValueError("unexpected rejection format")
        expected=f"{ident}-run-{run_id}-attempt-{attempt}.json"
    else:
        raise ValueError("invalid test ID")
    if e.filename!=expected:
        raise ValueError("report filename does not match identity")
    return expected,data


def prepare_archive(source, directory, archive_sha256, report_sha256, run_id, attempt):
    with Path(source).open("rb") as f:
        raw=f.read(LIMIT+1)
    name,data=verify_archive(raw,archive_sha256,report_sha256,run_id,attempt)
    directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    path=directory/name
    fd,tmp=tempfile.mkstemp(prefix=".mtr-",dir=directory)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        # Atomic exclusive publication on filesystems supporting hardlinks.
        # Fail closed if unsupported; never replace an existing report.
        os.link(tmp,path)
    finally:
        os.unlink(tmp)
    return path, hashlib.sha256(data).hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("directory",type=Path)
    p.add_argument("--archive-sha256",required=True)
    p.add_argument("--report-sha256",required=True)
    p.add_argument("--run-id",required=True,type=int)
    p.add_argument("--attempt",required=True,type=int)
    a=p.parse_args()
    path,digest=prepare_archive(a.archive,a.directory,a.archive_sha256,a.report_sha256,a.run_id,a.attempt)
    print(path,digest)


if __name__=="__main__":
    main()
