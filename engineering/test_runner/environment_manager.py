"""Prepare a fresh trusted checkout with a private environment and fixed tools."""
import json
import hashlib
from engineering.test_runner.environment_passport import PROBE, validate_passport
import os
import platform
import re
from pathlib import Path
from engineering.test_runner.test_executor import run_command


class EnvironmentError(RuntimeError):
    pass


def private_env(source, results):
    # No inherited MTA_*, GitHub token, cloud credentials, PYTHONPATH, UV overrides.
    keys = ("PATH", "SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE",
            "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "LANG", "LC_ALL")
    env = {k: source[k] for k in keys if k in source}
    for name in ("home", "tmp", "cache"):
        (results / name).mkdir()
    env.update(HOME=str(results / "home"), USERPROFILE=str(results / "home"),
               TMP=str(results / "tmp"), TEMP=str(results / "tmp"), TMPDIR=str(results / "tmp"),
               UV_CACHE_DIR=str(results / "cache"), UV_PROJECT_ENVIRONMENT=str(results / "venv"),
               UV_NO_PROGRESS="1", UV_NO_CONFIG="1", UV_NO_ENV_FILE="1",
               PYTHONUTF8="1", PYTHONNOUSERSITE="1", GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    return env


def prepare(job, target_commit, runner_commit, runner, target, results, uv, deadline,
            invoke=run_command):
    runner, target, results, uv = map(lambda p: Path(p).resolve(), (runner, target, results, uv))
    paths = (runner, target, results)
    if any(a == b or a.is_relative_to(b) or b.is_relative_to(a)
           for i, a in enumerate(paths) for b in paths[i+1:]):
        raise EnvironmentError("runner, target, results must be separate")
    if not uv.is_file() or not runner.is_dir() or not target.is_dir():
        raise EnvironmentError("missing trusted tool or checkout")
    if job["python_version"] != "3.14.10" or job["uv_version"] != "0.13.13":
        raise EnvironmentError("unsupported tool version")
    expected = {"ubuntu-26.04": "Linux", "windows-2025": "Windows"}.get(job["os"])
    if expected != platform.system():
        raise EnvironmentError("OS family mismatch")
    if any(not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha)
           for sha in (target_commit, runner_commit)):
        raise EnvironmentError("invalid SHA")
    results.mkdir(parents=True, exist_ok=False)
    env = private_env(os.environ, results)
    stages = []
    def step(name, argv, cwd):
        log = results / f"setup-{name}.log"
        result = invoke(argv, cwd, env, log, deadline)
        stages.append({"name": name, **result})
        if result["status"] != "COMPLETED" or result["exit_code"] != 0:
            raise EnvironmentError(f"setup failed: {name}")
        return log.read_text(encoding="utf-8", errors="replace").strip()
    try:
        for name, path, sha in (("runner", runner, runner_commit), ("target", target, target_commit)):
            if step(name+"-sha", ["git","rev-parse","HEAD"], path) != sha:
                raise EnvironmentError(f"{name} SHA mismatch")
            if step(name+"-clean", ["git","-c","core.autocrlf="+("true" if expected=="Windows" else "false"),"status","--porcelain","--untracked-files=all"], path):
                raise EnvironmentError(f"{name} checkout is dirty")
        if (target / ".env").exists() or (target / ".venv").exists():
            raise EnvironmentError("existing target environment")
        for file in ("pyproject.toml", "uv.lock"):
            if not (target / file).is_file():
                raise EnvironmentError(f"missing {file}")
        uv_text = step("uv", [str(uv), "--version"], target)
        if not uv_text.startswith("uv 0.13.13") or uv_text.split()[1] != "0.13.13":
            raise EnvironmentError("uv version mismatch")
        step("python", [str(uv),"python","install","3.14.10"], target)
        step("sync", [str(uv),"sync","--locked","--python","3.14.10","--group","dev","--group","test"], target)
        info = step("versions", [str(uv),"run","--no-sync","python","-c",
              PROBE], target)
        actual = json.loads(info.splitlines()[-1])
        if actual["python"] != job["python_version"] or actual["os"] != expected:
            raise EnvironmentError("actual environment mismatch")
        actual.update(uv=uv_text, runner_commit=runner_commit, target_commit=target_commit, job_id=job["job_id"])
        if actual["lock_sha256"] != hashlib.sha256((target/"uv.lock").read_bytes()).hexdigest():
            raise EnvironmentError("lock digest mismatch")
        validate_passport(actual,job,runner_commit,target_commit)
        with (results/"environment.json").open("x",encoding="utf-8") as f:
            json.dump(actual,f,sort_keys=True,indent=2)
        return env, actual, stages
    finally:
        (results / "setup.json").write_text(json.dumps(stages, indent=2), encoding="utf-8")
