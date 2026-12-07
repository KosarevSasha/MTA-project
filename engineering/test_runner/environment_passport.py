"""Collect and validate actual environment metadata."""
import re
import json

PROBE = """import platform, sqlite3, json, importlib.metadata as m, hashlib
from pathlib import Path
os_release = platform.freedesktop_os_release() if platform.system() == 'Linux' else {}
win = platform.win32_ver() if platform.system() == 'Windows' else ()
print(json.dumps(dict(python=platform.python_version(), os=platform.system(),
    os_version=os_release.get('PRETTY_NAME', platform.platform()),
    os_build=platform.version(), os_release=platform.release(),
    windows_version=list(win), architecture=platform.machine(),
    sqlite=sqlite3.sqlite_version, ruff=m.version('ruff'), ty=m.version('ty'),
    pytest=m.version('pytest'), lock_sha256=hashlib.sha256(Path('uv.lock').read_bytes()).hexdigest())))
"""
REQUIRED=("python","os","os_version","os_build","os_release","architecture","sqlite",
          "ruff","ty","pytest","uv","lock_sha256","runner_commit","target_commit","job_id")

def validate_passport(p, job, runner_commit, target_commit):
    if not isinstance(p,dict):
        raise ValueError("missing environment passport")
    for key in REQUIRED:
        if not isinstance(p.get(key),str) or not p[key].strip():
            raise ValueError("missing environment parameter: "+key)
    for key,n in (("lock_sha256",64),("runner_commit",40),("target_commit",40)):
        if not re.fullmatch("[0-9a-f]{"+str(n)+"}",p[key]):
            raise ValueError("invalid environment digest: "+key)
    expected={"ubuntu-26.04":"Linux","windows-2025":"Windows"}.get(job["os"])
    if (p["os"]!=expected or p["python"]!=job["python_version"] or
        p["uv"].split()[:2]!=["uv",job["uv_version"]] or p["job_id"]!=job["job_id"] or
        p["runner_commit"]!=runner_commit or p["target_commit"]!=target_commit):
        raise ValueError("environment passport identity/version mismatch")
    if expected=="Windows" and (not isinstance(p.get("windows_version"),list) or
        len(p["windows_version"])!=4 or not p["windows_version"][1]):
        raise ValueError("missing Windows build information")
    for key in ("sqlite","ruff","ty","pytest"):
        if not re.match(r"^\d+\.\d+",p[key]):
            raise ValueError("invalid tool version: "+key)
    return p

def read_passport(root, result, job):
    path=root/"environment.json"
    if not path.is_file() or path.is_symlink() or path.stat().st_size>65536:
        raise ValueError("missing or invalid environment evidence")
    p=json.loads(path.read_text(encoding="utf-8"))
    validate_passport(p,job,result["runner_commit"],result["target_commit"])
    if p!=result.get("environment"):
        raise ValueError("environment evidence disagrees")
    probe=json.loads((root/"setup-versions.log").read_text(encoding="utf-8").splitlines()[-1])
    if not all(probe.get(k)==p[k] for k in REQUIRED if k not in ("uv","runner_commit","target_commit","job_id")) or probe.get("windows_version")!=p.get("windows_version"):
        raise ValueError("environment probe disagrees")
    for key,name in (("uv","uv"),("runner_commit","runner-sha"),("target_commit","target-sha")):
        if (root/f"setup-{name}.log").read_text(encoding="utf-8").strip()!=p[key]:
            raise ValueError("environment setup evidence disagrees: "+key)
    return p
