"""Reconcile verified worker evidence with authoritative attempt-scoped job metadata."""
import copy
from engineering.test_runner.check_status import check_summary


def reconcile(identity, job, records, github_jobs):
    matches = [j for j in github_jobs if j.get("name") == "MTR " + job["job_id"]]
    if len(matches) == 1:
        meta = {k: matches[0].get(k) for k in
                ("id", "name", "status", "conclusion", "started_at", "completed_at")}
    else:
        meta = None
    summary = check_summary(job, records, skipped=bool(meta and meta["status"]=="completed" and meta["conclusion"]=="skipped"))
    def terminal(status, reason):
        return [{**identity, "status":status, "reason":reason,
                 "github_job":meta, "prior_records":copy.deepcopy(records),
                 "check_results":summary,
                 "unconfirmed_checks":[k for k,v in summary.items() if v["reason"]=="execution outcome unconfirmed"]}]
    if meta is None or meta["status"] != "completed" or type(meta["id"]) is not int:
        return terminal("ERROR", "missing, ambiguous or nonterminal GitHub job metadata")
    conclusion = meta["conclusion"]
    if len(records) > 1:
        return terminal("ERROR", "duplicate worker results")
    if conclusion == "success":
        if not records:
            return terminal("ERROR", "successful GitHub job missing worker evidence")
        if records[0].get("status") == "CANCELLED":
            return terminal("ERROR", "worker cancellation contradicts GitHub success")
        return [{**records[0], "github_job":meta,"check_results":summary}]
    if conclusion == "cancelled":
        if records and records[0].get("status") in ("ERROR","FAILED"):
            return [{**records[0], "github_job":meta}]
        # GitHub also returns cancelled for hard job timeouts. Never infer intent.
        return terminal("ERROR", "GitHub job cancelled; cause unconfirmed (timeout or cancellation)")
    return terminal("ERROR", f"GitHub job conclusion: {conclusion}")
