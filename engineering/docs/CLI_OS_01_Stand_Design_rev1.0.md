# CLI-OS-01 — specialized platform verification plan, rev 1.0

2026-12-09. Chief engineer approved the proposed separate workflow, existing
engineering/test-runner branch and six-stage implementation sequence.
This document records the approval and technical design for CLI-OS-01.1.
Candidate server: 4664f8512d853e970362dfa155462648889009b2 (INT-041 PASSED).
Not deployment approval or final CLI acceptance.

## Scope
Separate workflow .github/workflows/mtr-cli-os-01.yml and scripts under
engineering/platform_tests/cli_os_01/. No changes to MTR core, server HTTP
schema admission, firmware or PROD. Only fresh GitHub-hosted disposable VMs
ubuntu-26.04 and windows-2025. Exact pinned runner/target SHA; no arbitrary
request commands, no secrets, no self-hosted runner, contents read.
Do not start if fixed config directory already exists; never modify a preexisting
installation. Fixed config locations as approved in E9.4. No runtime override.
Use Python 3.14.10 and uv 0.13.13, locked dependencies.
Separate privileged provisioning, unprivileged CLI execution, privileged
observation. Verify real/effective UID or process SID and lack of elevated
privileges. Do not equate group membership with a registered identity.
Build a disposable schema-10 database using existing migrations and seed
one device/product; use separate files for DEV/TEST. Never point at a real DB.
The MVP permits trusted engineering users direct filesystem access to DB;
this test does not claim that direct SQLite modification is prevented.
Precreate the maintenance sidecar with deliberately scoped permissions for
authorized engineering users; do not delete live locks.
Linux provisioning: root-owned /etc/mta, directory 0755, files 0644,
ordinary local users with distinct UIDs, run via trusted OS account switch.
Windows provisioning: dedicated local standard users, distinct SIDs,
SYSTEM/Administrators ownership, explicit read-only ACL for test users,
native token launch with non-elevated credentials. Do not relax system-wide
C: or ProgramData ACLs to force PASS. If ancestor policy rejects stock image,
record actual descriptor and fail the positive test. No policy bypass.
Keep credentials ephemeral and outside logs; no credential export.

## Mandatory cases on each OS
OS-01 ENGINEER permitted; OS-02 DEVELOPER permitted; OS-03 OPERATOR denied;
OS-04 unregistered denied; OS-05 disabled denied; OS-06 unsafe config denied;
OS-07 unsafe parent denied; OS-08 environment identity spoof denied;
OS-09 revoke registry after confirmation prompt but before affirmative input,
then deny APPLY; OS-10 PROD denied; OS-11 real preview/apply/history succeeds;
OS-12 same author and immutable UUID/payload replay returns already_applied.
For denial compare logical DB snapshots before/after, including migration
ledger and all tables. Positive apply only inventory and stock_corrections
may change. Confirm exact actor and revision. Native ACL evidence must include
actual owner, DACL/ACE cases, inherited grants, reparse rejection and file
replacement rights, with no modification of shared system ACLs.
Record preflight request stderr, structured stdout, exit status, duration,
and snapshot digest. Do not record credentials. Separate failure of CLI
from provisioning or incomplete evidence. No skipped mandatory cases.
For OS-09 use actual interactive stdin/TTY (PTY or equivalent Windows console)
and a deterministic prompt synchronization; do not mock isatty or authorization.
If unsupported, report incomplete evidence, not PASS.
Measure SQLite lock wait and transaction duration separately in controlled
disposable DB scenarios; five-second busy timeout is not absolute command bound.

## Report contract
Version 1; run and attempt, runner/target SHA, OS, tool versions, test IDs,
expected/actual status and exit code, actor evidence, duration, before/after
snapshot hashes, result PASSED/FAILED/ERROR, sanitized logs and SHA256
manifest. Per-OS evidence uploaded even on failure. Aggregate 24 mandatory
cases, plus supplemental ACL and lock measurements; no acceptance on missing
evidence. Separate immutable engineering conclusion and manual acceptance.
Archive INT-040/041 reports and passports before defect closure.
Do not report acceptance until independent verification and chief engineer
decision. Scope: trusted prototype DEV/TEST only.

## Implementation sequence
1. Stand design (this document).
2. Linux scenarios.
3. Windows scenarios.
4. Execute and report.
5. Diagnose and correct within approved limits.
6. Independent verification and conclusion.
The workflow is not yet implemented or executed; provisioning feasibility
and native console synchronization require engineering verification.
