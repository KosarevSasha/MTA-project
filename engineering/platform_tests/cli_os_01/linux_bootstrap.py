"""Privileged bootstrap for an isolated GitHub-hosted Linux VM only.

Invocation: root-owned Python linux_bootstrap.py WHEEL REPORT RUNNER_SHA TARGET_SHA
The workflow must build the wheel from the pinned target; this bootstrap creates
an isolated venv using
the pinned interpreter and installs the supplied wheel offline, without deps.
CLI uses stdlib only. No credentials or real data are needed.
"""
import grp
import hashlib
import json
import os
import platform
import pwd
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

import linux_cases as cases

TARGET = "4664f8512d853e970362dfa155462648889009b2"
GROUP = "mtaosdb"


def run(*args):
    subprocess.run(args, check=True, timeout=120, env={
        "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
        "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
    })


def absent_account(name, lookup):
    try:
        lookup(name)
    except KeyError:
        return
    raise RuntimeError("Preexisting account or group: " + name)


def main():
    wheel, report = map(lambda x: Path(x).resolve(strict=False), sys.argv[1:3])
    runner_sha, target_sha = sys.argv[3:5]
    cases.require(sys.platform == "linux" and os.getuid() == os.geteuid() == 0,
                  "Root Linux bootstrap required")
    cases.require(os.environ.get("GITHUB_ACTIONS") == "true" and
                  os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted",
                  "Only disposable GitHub-hosted VM supported")
    cases.require(target_sha == TARGET and len(runner_sha) == 40
                  and all(c in "0123456789abcdef" for c in runner_sha),
                  "Unexpected candidate identity")
    cases.require(sys.version_info[:3] == (3, 14, 10), "Wrong Python")
    cases.require(wheel.is_file() and wheel.suffix == ".whl", "Missing wheel")
    cases.require(not report.exists() and not report.is_symlink() and
                  report.parent.is_dir(), "Report destination unavailable")
    for path in (cases.CONFIG, cases.ROOT):
        cases.require(not path.exists() and not path.is_symlink(), "Existing installation")
    for name in cases.USERS:
        absent_account(name, pwd.getpwnam)
        absent_account(name, grp.getgrnam)
    absent_account(GROUP, grp.getgrnam)
    # No existing system configuration is modified. Created accounts have no
    # password and no supplementary privileged groups. VM disposal is cleanup.
    metadata = dict(version=1, platform="linux", runner_commit=runner_sha,
                    target_commit=target_sha, run_id=os.environ.get("GITHUB_RUN_ID"),
                    run_attempt=os.environ.get("GITHUB_RUN_ATTEMPT"),
                    python=sys.version.split()[0], os_release=platform.platform(),
                    uv_version=os.environ.get("MTA_TEST_UV_VERSION"),
                    wheel_sha256=hashlib.sha256(wheel.read_bytes()).hexdigest())
    try:
        os.umask(0o022)
        cases.ROOT.mkdir(mode=0o755)
        cases.CONFIG.mkdir(mode=0o755)
        run("/usr/sbin/groupadd", GROUP)
        for name in cases.USERS:
            argv = ["/usr/sbin/useradd", "--no-create-home", "--user-group",
                    "--shell", "/usr/sbin/nologin"]
            if name in {"mtaoseng", "mtaosdev"}:
                argv += ["--groups", GROUP]
            run(*argv, name)
        # A venv alone is not relocatable: copy the entire pinned base runtime
        # into the fresh protected installation before creating the venv.
        source = Path(sys.base_prefix).resolve(strict=True)
        runtime = cases.ROOT / "python"
        shutil.copytree(source, runtime, symlinks=False)
        # Normalize permissions only in the newly created private fixture tree.
        for directory, subdirs, files in os.walk(runtime):
            Path(directory).chmod(0o755)
            for name in files:
                p = Path(directory) / name
                p.chmod(0o755 if p.stat().st_mode & 0o111 else 0o644)
        interpreter = runtime / "bin/python3.14"
        probe = subprocess.check_output(
            [str(interpreter), "-I", "-c",
             "import sys,encodings,sqlite3; print(sys.base_prefix)"],
            text=True, timeout=30).strip()
        cases.require(Path(probe).resolve() == runtime, "Base runtime not relocated")
        run(str(interpreter), "-I", "-m", "venv", "--copies", str(cases.ROOT / "venv"))
        python = cases.ROOT / "venv/bin/python"
        run(str(python), "-I", "-m", "pip", "install", "--no-index",
            "--no-deps", "--disable-pip-version-check", str(wheel))
        data = cases.ROOT / "data"
        data.mkdir(mode=0o770)
        os.chown(data, 0, grp.getgrnam(GROUP).gr_gid)
        data.chmod(0o2770)
        # Execute fixture creation and scenarios with the installed package,
        # not imports from the target checkout.
        scripts = cases.ROOT / "scripts"
        scripts.mkdir(mode=0o755)
        shutil.copyfile(Path(cases.__file__), scripts / "linux_cases.py")
        helper = scripts / "run_cases.py"
        helper.write_text(
            "import sys,os,grp\nfrom pathlib import Path\n"
            "import linux_cases as c\n"
            "for env in ('test','dev'):\n"
            "    p=c.ROOT/'data'/f'{env}.db'\n"
            "    c.seed(p)\n"
            "    for f in (p,p.with_name(p.name+'.maintenance.lock')):\n"
            "        os.chown(f,0,grp.getgrnam('mtaosdb').gr_gid)\n"
            "        f.chmod(0o660)\n"
            "c.write_json(c.CONFIG/'mta_environments.json',"
            "dict(schema_version=1,environments={e.upper():"
            "dict(database_path=str((c.ROOT/'data'/f'{e}.db').resolve())) "
            "for e in ('test','dev')}))\n"
            "sys.exit(c.run_cases(Path(sys.argv[1])))\n", encoding="utf-8")
        result = subprocess.run([str(python), str(helper), str(report)],
                                cwd=cases.ROOT, timeout=600, check=False,
                                env={"PATH":"/usr/bin:/bin","PYTHONUTF8":"1",
                                     "PYTHONDONTWRITEBYTECODE":"1"})
        if not report.is_file():
            raise RuntimeError(f"Scenario driver exited {result.returncode} before report; see bootstrap.log")
        payload = json.loads(report.read_text(encoding="utf-8"))
        payload.update(metadata)
        report.write_text(json.dumps(payload, sort_keys=True, indent=2), encoding="utf-8")
        return 0 if result.returncode == 0 and payload["status"] == "PASSED" else 1
    except Exception as error:
        payload = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else {}
        payload.update(metadata)
        payload.update(status="FAILED" if payload.get("status") == "FAILED" else "ERROR",
                       issue=str(error))
        report.write_text(json.dumps(payload, sort_keys=True, indent=2), encoding="utf-8")
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
