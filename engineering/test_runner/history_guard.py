"""Append-only engineering history audit; not a GitHub pre-receive hook."""
import re
import sys
from pathlib import Path
from engineering.test_runner.request_manager import git, output, require_commit, RequestRejected, RegistrationError

BASELINE = "13dc22b681f8ec4bd3ddbe619b663eaee327ff56"
ROOTS = ("engineering/requests/", "engineering/recovery_requests/", "engineering/reports/")


def audit(repo, head, baseline=BASELINE):
    if output(repo, "rev-parse", "--is-shallow-repository") != "false":
        raise RegistrationError("full history required for append-only audit")
    require_commit(repo, baseline)
    require_commit(repo, head)
    if git(repo, "merge-base", "--is-ancestor", baseline, head, allowed=(0,1)).returncode:
        raise RequestRejected("engineering history baseline missing")
    previous = baseline
    commits = output(repo, "rev-list", "--reverse", "--first-parent", f"{baseline}..{head}").splitlines()
    added = 0
    for commit in commits:
        if output(repo, "rev-list", "--parents", "-n", "1", commit).split() != [commit, previous]:
            raise RequestRejected("engineering history must be linear")
        parts = git(repo, "diff", "--name-status", "-z", "--no-renames", previous, commit,
                    "--", *ROOTS).stdout.split(b"\0")
        if parts[-1] != b"" or (len(parts)-1)%2:
            raise RegistrationError("malformed history diff")
        for status, raw in zip(parts[:-1:2], parts[1:-1:2]):
            path = raw.decode("utf-8", errors="strict")
            if status != b"A":
                raise RequestRejected(f"immutable history changed: {commit} {path}")
            root = next((p for p in ROOTS if path.startswith(p)), None)
            if root is None or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\.json", path[len(root):]):
                raise RequestRejected(f"invalid new history path: {path}")
            if not output(repo, "ls-tree", commit, "--", path).startswith("100644 blob "):
                raise RequestRejected(f"history record must be regular file: {path}")
            added += 1
        previous = commit
    if previous != head:
        raise RequestRejected("engineering history head not reached")
    return {"commits":len(commits),"additions":added}


if __name__ == "__main__":
    result = audit(Path.cwd(), sys.argv[1])
    print("MTR HISTORY PASSED", result, flush=True)
