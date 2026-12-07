"""Independent acceptance checks for DEV-04 command evidence."""
from engineering.test_runner.result_collector import fingerprint, junit, EvidenceError


def validate(job, facts, root):
    outcomes, issues = {}, list(facts["issues"])
    checks = facts["checks"]
    if set(checks) != set(job["checks"]):
        issues.append("execution checks differ from plan")
    for name, saved in facts["files"].items():
        try:
            if fingerprint(root, name) != saved:
                issues.append(f"evidence changed: {name}")
        except (EvidenceError, OSError) as exc:
            issues.append(str(exc))
    for check in job["checks"]:
        record = checks.get(check, {})
        steps = record.get("steps", [])
        status = "ERROR"
        if record.get("status") == "NOT_RUN":
            outcomes[check] = "NOT_RUN"
            continue
        required = [f"{check}-1.log"]
        if check == "wheel_smoke":
            required.append("wheel-smoke.log")
        if len(steps) != len(required):
            issues.append(f"{check}: incomplete command evidence")
        elif any(s.get("log") != name or name not in facts["files"]
                 for s, name in zip(steps, required)):
            issues.append(f"{check}: missing command log")
        elif any(s.get("status") != "COMPLETED" or type(s.get("exit_code")) is not int for s in steps):
            issues.append(f"{check}: command not completed")
        elif check == "wheel_smoke" and steps[0]["exit_code"] != 0:
            issues.append("wheel build did not complete successfully")
        else:
            code = steps[-1]["exit_code"]
            if check == "pytest":
                try:
                    counts = junit(root)
                    if counts != facts["pytest"] or "pytest.xml" not in facts["files"]:
                        raise EvidenceError("missing or inconsistent collected JUnit")
                    acc = job["acceptance"]
                    count_ok = (counts["tests"] == acc["expected_tests"] if "expected_tests" in acc
                                else counts["tests"] >= acc["min_tests"])
                    limits_ok = all(counts[k] <= acc["max_"+k] for k in ("failures","errors","skipped"))
                    if code not in (0, 1) or (code == 0 and (counts["failures"] or counts["errors"])) or (code == 1 and not (counts["failures"] or counts["errors"])):
                        issues.append("pytest exit code inconsistent or infrastructure error")
                    else:
                        status = "PASSED" if code == 0 and count_ok and limits_ok and counts["tests"] > 0 else "FAILED"
                except (EvidenceError, OSError) as exc:
                    issues.append(str(exc))
            elif code in (0, 1):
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
    return {"status": final, "checks": outcomes, "issues": issues, "pytest": facts["pytest"]}
