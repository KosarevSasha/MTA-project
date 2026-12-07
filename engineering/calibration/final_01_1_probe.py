"""Fixed internal timeout calibration using actual command executor, no server test claim."""
import json
import os
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from engineering.test_runner.test_executor import Deadline, run_command
from engineering.test_runner.workflow_cli import job_identity, write_json, utc

plan=json.loads(os.environ["MTR_PLAN"])
job=json.loads(os.environ["MTR_JOB"])
assert job in plan["jobs"] and job["job_id"]=="MTR-FINAL-01.1-J03"
root=Path.cwd().parent/"evidence"
root.mkdir()
r=job_identity(plan,job)
r["started_at"]=utc()
step=run_command([sys.executable,"-c","import time; print('internal probe started',flush=True); time.sleep(30)"],Path.cwd(),os.environ,root/"timeout-probe.log",Deadline(2))
r.update(status="ERROR",reason="TIMEOUT: internal execution deadline" if step["reason"]=="timeout" else "unexpected probe outcome",probe=step,finished_at=utc(),unconfirmed_checks=job["checks"])
write_json(root/"result.json",r)
print("FINAL-01.1 internal probe",step,flush=True)
assert step["status"]=="ERROR" and step["reason"]=="timeout"
