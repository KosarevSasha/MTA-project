"""Independent acceptance checks for DEV-04 command evidence."""
from engineering.test_runner.result_collector import fingerprint, junit, EvidenceError
from engineering.test_runner.profile_catalog import xml_names
from engineering.test_runner.pytest_evidence import verify_iterations


def validate(job, facts, root):
    outcomes, issues = {}, list(facts["issues"])
    checks = facts["checks"]
    if set(checks) != set(job["checks"]):
        issues.append("execution checks differ from plan")
    damaged=set()
    pytest_details=[]
    for name, saved in facts["files"].items():
        try:
            if fingerprint(root, name) != saved:
                damaged.add(name)
                issues.append(f"evidence changed: {name}")
        except (EvidenceError, OSError) as exc:
            damaged.add(name)
            issues.append(str(exc))
    for check in job["checks"]:
        record = checks.get(check, {})
        steps = record.get("steps", [])
        status = "ERROR"
        if record.get("status") == "NOT_RUN":
            if steps or record.get("reason")!="deadline exhausted":
                outcomes[check]="ERROR"
                issues.append(f"{check}: unconfirmed non-execution")
            else:
                outcomes[check]="NOT_RUN"
            continue
        if check == "pytest":
            status,pytest_details,extra=verify_iterations(job,record,facts,root,damaged)
            issues.extend(extra)
            if status=="PASSED" and record.get("status")!="PASSED":
                status="ERROR"
                issues.append("pytest: inconsistent executor status")
            outcomes[check]=status
            continue
        required = [f"{check}-1.log"]
        if check == "wheel_smoke":
            required.append("wheel-smoke.log")
        if len(steps) != len(required):
            issues.append(f"{check}: incomplete command evidence")
        elif any(s.get("log") != name or (name not in facts["files"] or name in damaged)
                 for s, name in zip(steps, required)):
            issues.append(f"{check}: missing command log")
        elif any(s.get("status") != "COMPLETED" or type(s.get("exit_code")) is not int for s in steps):
            issues.append(f"{check}: command not completed")
        elif check == "wheel_smoke" and steps[0]["exit_code"] != 0:
            issues.append("wheel build did not complete successfully")
        else:
            code = steps[-1]["exit_code"]
            if code in (0, 1):
                status = "PASSED" if code == 0 else "FAILED"
            else:
                issues.append(f"{check}: unexpected exit code {code}")
            if record.get("status") not in ("PASSED", "FAILED") or (status == "PASSED" and record.get("status") != "PASSED"):
                status = "ERROR"
                issues.append(f"{check}: inconsistent executor status")
        outcomes[check] = status
    values = set(outcomes.values())
    if issues or values & {"ERROR","NOT_RUN"} or not outcomes:
        final = "ERROR"
    elif "FAILED" in values:
        final = "FAILED"
    else:
        final = "PASSED"
    result={"status": final, "checks": outcomes, "issues": issues, "pytest": facts["pytest"]}
    if pytest_details:
        result["pytest_details"]=pytest_details
    return result
