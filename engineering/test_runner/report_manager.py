"""Versioned matrix report, with fail-closed identity and evidence checks."""
import copy
from engineering.test_runner.check_status import check_summary
import hashlib
import json
import re
from pathlib import Path


TERMINAL = {"PASSED", "FAILED", "ERROR", "CANCELLED"}
CHECK_STATES = {"PASSED", "FAILED", "ERROR", "NOT_RUN"}


def canonical_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False) + "\n").encode("utf-8")


def plan_digest(plan):
    return hashlib.sha256(canonical_bytes(plan)).hexdigest()


def positive_int(value):
    return type(value) is int and value > 0


def sha256(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def aggregate(plan, results, run_id, run_attempt, *, finished):
    """Return a report without modifying input; caller supplies authoritative run state.

    Results are envelopes from the trusted integration layer, not arbitrary target output.
    Artifact transfer verification must happen before the layer sets verified=True.
    """
    if not positive_int(run_id) or not positive_int(run_attempt) or type(finished) is not bool:
        raise ValueError("invalid run identity or state")
    jobs = plan["jobs"]
    ids = [j["job_id"] for j in jobs]
    if plan["plan_version"] != 1 or not 1 <= len(ids) <= 4 or len(ids) != len(set(ids)):
        raise ValueError("invalid plan")
    digest = plan_digest(plan)
    buckets = {ident: [] for ident in ids}
    unexpected = []
    issues = []
    for result in results:
        if not isinstance(result, dict) or not isinstance(result.get("job_id"), str) or result["job_id"] not in buckets:
            unexpected.append(copy.deepcopy(result))
            issues.append("unexpected result")
        else:
            buckets[result["job_id"]].append(result)
    rows = []
    for job in jobs:
        ident = job["job_id"]
        records = buckets[ident]
        row = {"job_id": ident, "os": job["os"], "http_schema": job["http_schema"],
               "status": "PENDING", "issues": [], "records": copy.deepcopy(records)}
        problems = row["issues"]
        if not records:
            if finished:
                problems.append("missing job result")
        elif len(records) != 1:
            problems.append("duplicate job result")
        else:
            r = records[0]
            expected = {"result_version": 1, "test_id": plan["test_id"], "job_id": ident,
                        "runner_commit": plan["runner_commit"], "target_commit": plan["target_commit"],
                        "plan_sha256": digest, "run_id": run_id, "run_attempt": run_attempt,
                        "os": job["os"], "http_schema": job["http_schema"]}
            for key, value in expected.items():
                if type(r.get(key)) is not type(value) or r.get(key) != value:
                    problems.append(f"identity mismatch: {key}")
            status = r.get("status")
            if status not in TERMINAL:
                problems.append("invalid terminal status")
            else:
                row["status"] = status
            validation = r.get("validation")
            if status in ("PASSED", "FAILED"):
                if not isinstance(validation, dict) or validation.get("status") != status:
                    problems.append("missing or inconsistent validation")
                else:
                    checks = validation.get("checks")
                    if not isinstance(checks, dict) or set(checks) != set(job["checks"]):
                        problems.append("validation checks differ from plan")
                    elif any(v not in ("PASSED", "FAILED") for v in checks.values()):
                        problems.append("incomplete or invalid checks")
                    elif (status == "PASSED") != all(v == "PASSED" for v in checks.values()):
                        problems.append("inconsistent check outcomes")
                    if validation.get("issues") != []:
                        problems.append("validation issues present or absent field")
                    if "pytest" in job["checks"] and isinstance(checks, dict) and checks.get("pytest") == "PASSED":
                        counts = validation.get("pytest")
                        keys = ("tests", "cases", "passed", "failures", "errors", "skipped")
                        if not isinstance(counts, dict) or any(type(counts.get(k)) is not int or counts[k] < 0 for k in keys):
                            problems.append("invalid pytest counters")
                        else:
                            acc = job["acceptance"]
                            total = counts["tests"]
                            if (total <= 0 or counts["cases"] != total or
                                counts["passed"] + sum(counts[k] for k in ("failures","errors","skipped")) != total or
                                any(counts[k] > acc["max_"+k] for k in ("failures","errors","skipped")) or
                                ("expected_tests" in acc and total != acc["expected_tests"] * job.get("repetitions",1)) or
                                ("min_tests" in acc and total < acc["min_tests"] * job.get("repetitions",1))):
                                problems.append("pytest counters violate plan")
                artifact = r.get("artifact")
                if (not isinstance(artifact, dict) or not positive_int(artifact.get("id")) or
                    not sha256(artifact.get("sha256")) or artifact.get("verified") is not True):
                    problems.append("missing or unverified artifact")
            elif status in ("ERROR", "CANCELLED"):
                if not isinstance(r.get("reason"), str) or not r["reason"].strip():
                    problems.append("missing terminal reason")
        if problems:
            row["status"] = "ERROR"
        if finished or records:
            # Reconciled terminal evidence has explicit outcomes. If identity
            # or artifact association is inconsistent, do not trust them.
            summary = records[0].get("check_results") if len(records)==1 and not problems else None
            if (not isinstance(summary,dict) or set(summary)!=set(job["checks"]) or
                any(not isinstance(v,dict) or v.get("status") not in CHECK_STATES or
                    not isinstance(v.get("reason"),str) or not v["reason"].strip() for v in summary.values())):
                summary=check_summary(job,records if not problems else [])
            if len(records)==1 and not problems and records[0].get("status") in ("PASSED","FAILED"):
                confirmed=check_summary(job,records)
                if any(summary[k]["status"]!=confirmed[k]["status"] for k in job["checks"]):
                    row["status"]="ERROR"
                    problems.append("check summary contradicts verified validation")
                    summary=confirmed
            row["check_results"]=copy.deepcopy(summary)
        rows.append(row)
    artifact_ids = {}
    for row in rows:
        for record in row["records"]:
            artifact = record.get("artifact")
            if isinstance(artifact, dict) and positive_int(artifact.get("id")):
                aid = artifact["id"]
                if aid in artifact_ids:
                    for other in (row, artifact_ids[aid]):
                        other["status"] = "ERROR"
                        other["issues"].append("reused artifact ID")
                        other["check_results"]={k:dict(status="ERROR",reason="ambiguous artifact association")
                                                for k in other["check_results"]}
                else:
                    artifact_ids[aid] = row
    violations=[]
    for row in rows:
        # Keep job/check context, no deduplication by message across operations.
        for check, outcome in row.get("check_results",{}).items():
            if outcome["status"] in ("FAILED","ERROR","NOT_RUN"):
                violations.append(dict(job_id=row["job_id"],check=check,
                    status=outcome["status"],reason=outcome["reason"]))
        for reason in row["issues"]:
            violations.append(dict(job_id=row["job_id"],check=None,status="ERROR",reason=reason))
        evidence=list(row["records"])
        for record in row["records"]:
            for prior in record.get("prior_records",[]):
                if (isinstance(prior,dict) and isinstance(prior.get("artifact"),dict)
                    and prior["artifact"].get("verified") is True
                    and all(prior.get(k)==record.get(k) for k in ("result_version","test_id","job_id","runner_commit","target_commit","plan_sha256","run_id","run_attempt","os","http_schema"))):
                    evidence.append(prior)
        for record in evidence:
            for reason in record.get("verification_issues",[]):
                violations.append(dict(job_id=row["job_id"],check=None,status="ERROR",reason=reason))
            validation=record.get("validation") or {}
            for iteration in validation.get("pytest_details",[]):
                if iteration["status"]!="PASSED":
                    violations.append(dict(job_id=row["job_id"],check="pytest",iteration=iteration["iteration"],status=iteration["status"],reason="; ".join(iteration["reasons"]) or "test acceptance failed"))
                for case in iteration["cases"]:
                    violations.append(dict(job_id=row["job_id"],check="pytest",iteration=iteration["iteration"],status="FAILED" if case["outcome"]=="failure" else "ERROR" if case["outcome"]=="error" else "SKIPPED",reason="verified JUnit case outcome",testcase=copy.deepcopy(case)))
            for reason in validation.get("issues",[]):
                violations.append(dict(job_id=row["job_id"],check=None,status="ERROR",reason=reason))
            if record.get("status") in ("ERROR","CANCELLED") and record.get("reason"):
                violations.append(dict(job_id=row["job_id"],check=None,status=record["status"],reason=record["reason"]))
    statuses = {row["status"] for row in rows}
    if not finished:
        status = "IN_PROGRESS"
    elif issues or "ERROR" in statuses or "PENDING" in statuses:
        status = "ERROR"
    elif "FAILED" in statuses:
        status = "FAILED"
    elif "CANCELLED" in statuses:
        status = "CANCELLED"
    else:
        status = "PASSED"
    return {"report_version": 1, "test_id": plan["test_id"],
            "runner_commit": plan["runner_commit"], "target_commit": plan["target_commit"],
            "run_id": run_id, "run_attempt": run_attempt, "plan_sha256": digest,
            "finished": finished, "status": status, "plan": copy.deepcopy(plan),
            "jobs": rows, "unexpected_results": unexpected, "issues": issues, "violations":violations}


def save_report(report, directory):
    """Exclusive creation: no overwrites, one terminal report per run attempt."""
    if report.get("finished") is not True or report.get("status") not in TERMINAL:
        raise ValueError("only terminal reports may be archived")
    ident = report["test_id"]
    if not isinstance(ident, str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,79}", ident):
        raise ValueError("invalid test ID")
    run, attempt = report["run_id"], report["run_attempt"]
    if not positive_int(run) or not positive_int(attempt):
        raise ValueError("invalid run identity")
    data = canonical_bytes(report)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{ident}-run-{run}-attempt-{attempt}.json"
    with path.open("xb") as stream:
        stream.write(data)
    return path, hashlib.sha256(data).hexdigest()
