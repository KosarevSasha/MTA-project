"""Fixed fault-injection calibration; not a normal registered request."""
import json
import os
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from engineering.test_runner.test_planner import build_plan
from engineering.test_runner.report_manager import plan_digest

req=json.loads(Path("engineering/requests/MTR-INT-012.json").read_text(encoding="utf-8"))
req.update(test_id="MTR-FINAL-01.1", parent_test_id="MTR-FINAL-01",
           level="L3", profile="REGRESSION", environments=["ubuntu-26.04"],
           development_stage="FINAL-01.1", description="Fixed hard timeout calibration")
plan=build_plan(req,os.environ["GITHUB_SHA"])
plan["jobs"][1]["timeout_minutes"]=1
plan["jobs"].append({**plan["jobs"][1],"job_id":"MTR-FINAL-01.1-J03","timeout_minutes":3})
plan["max_parallel_jobs"]=3
with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:
    for key,value in (("plan",plan),("matrix",{"include":plan["jobs"]})):
        f.write(key+"="+json.dumps(value,separators=(",",":"))+"\n")
print("FINAL-01 plan",plan_digest(plan),flush=True)
