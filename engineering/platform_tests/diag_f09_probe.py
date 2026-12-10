"""DIAG-F09: exercise actual pilot failure-output path with synthetic subprocesses."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

pilot = Path(__file__).with_name("ds04_pilot.py")
# Execute actual pilot with a controlled subprocess.run substitute.
# No production tests or files are altered; this is a runner unit probe.
with tempfile.TemporaryDirectory() as tmp:
    env = dict(os.environ, PYTHONIOENCODING="cp1252:strict")
    harness = """
import runpy, subprocess, sys
from pathlib import Path
original = subprocess.run
def fake(command, **kwargs):
    stream = kwargs['stdout']
    if 'pytest' in command:
        stream.write('Ошибка испытания: кириллица, ☃'.encode('utf-8') + b'\\xff')
        return subprocess.CompletedProcess(command, 1)
    stream.write(b'v22.0.0' if '--version' in command else b'OK')
    return subprocess.CompletedProcess(command, 0)
subprocess.run = fake
sys.argv = [sys.argv[1], '--output', sys.argv[2], '--target', 'synthetic', '--runner', 'synthetic']
runpy.run_path(sys.argv[0], run_name='__main__')
"""
    p = subprocess.run([sys.executable, "-c", harness, str(pilot), tmp],
                       env=env, capture_output=True, timeout=30)
    assert p.returncode == 1, p.returncode
    output = p.stdout.decode("utf-8")
    assert "Ошибка испытания: кириллица, ☃" in output
    assert "UnicodeEncodeError" not in p.stderr.decode("utf-8", errors="replace")
    report = json.loads((Path(tmp) / "report.json").read_text(encoding="utf-8"))
    assert report["outcome"] == "FAILED"
    assert report["checks"]["pytest"]["exit_code"] == 1
    assert all(report["checks"][k]["exit_code"] == 0 for k in ("ruff", "ty", "javascript"))
    assert (Path(tmp) / "pytest.log").read_bytes().endswith(b"\xff")
    print("DIAG-F09 PASS: failure preserved, UTF-8 output, raw log intact, static gates executed")
