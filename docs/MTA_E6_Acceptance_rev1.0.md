# MTA Server v1.6-DIAG — E6 DEV acceptance rev 1.0

Date: 2026-12-06
Branch: feature/v1.6-diag
Tested code commit: e4d94480f199feb2f1633cf51f5bf1b513d5ffb4
Previous milestone: v1.6-diag-e5-complete (b2b52e0).
Scope: Windows DEV, API v1, operational schema 4, sale session scope.
Status: DEV acceptance passed within tested scope; not production approval.

## Acceptance evidence

User-provided terminal screenshots:
- E6.2: 296 passed in 38.90s; seven targeted in 9.12s; Ruff, ty, wheel and resource smoke checks passed.
- E6.3: 300 passed in 38.71s; four targeted in 2.28s; Ruff and ty passed.
- E6.4: 311 passed in 48.46s; eleven targeted in 10.98s; Ruff and ty passed.
- E6.5a: eight targeted passed in 3.17s; full regression 319 passed in 50.99s.
- Final Ruff and ty: All checks passed.
- Final wheel build: mta_project-0.1.0-py3-none-any.whl successfully built.
- Final tests/check_migration_wheel.py: Wheel resource smoke test passed.

Environment: Windows, Python 3.14.8, pytest 9.1.1.
Tests executed by project engineer; evidence reviewed from screenshots, not independently rerun.

## Accepted scope

D1–D8: migration 004 replaces global session uniqueness with UNIQUE(device_id, session_id).
Historical sale fields, primary keys, foreign keys and AUTOINCREMENT high-water
mark preserved in tested migration cases, including empty sales.
Event ID comparison takes precedence. New validated SALE checks session under
BEGIN IMMEDIATE. Same-device repeated sessions register SESSION_CONFLICT in a
separate transaction; HTTP 409 only after registry commit.
Concurrent two-request cases and injected registry/history/commit failures
passed, with accounting preservation and retry checks.
Schemas 0–1 return 503 for repeated same-device sessions; schemas 2–4 return
409. Cross-device identical session IDs remain restricted on schemas 0–3
(400) and are accepted on schema 4. Identical consistent retries return 200.

## Final audit findings

E6-F01: sale projection consistency checked before SESSION_CONFLICT.
E6-F02: sale projection consistency checked before identical SALE ACK.
Missing or inconsistent historical projection returns safe 503 without
automatic repair. A new Event ID for a session with an orphaned SALE event
is also refused. Eight targeted regressions passed, including equivalent
timestamps with different timezone offsets.
Both findings accepted within tested scope. Migrations 001–004 unchanged
during final remediation.

## Residual limitations and release gates

- Per-event consistency checks are not a comprehensive historical ledger audit.
- Additional events lookup for orphaned SALE may require indexing/performance review.
- Two-request concurrency tests are not stress or production load tests.
- E5 residual limitations and deferred tasks F06/F07/FW01/FW02 remain applicable.
- Before deployment, verify real historical data, firmware ACK/409/503 behavior,
  fault dictionary, credentials, infrastructure logs, and schema 4 migration
  on a verified backup. No automatic history repair or startup migration.
- FirstVDS not modified or tested. No production readiness claim.

## Checkpoint

Documentation-only acceptance commit. Create annotated tag
v1.6-diag-e6-complete on the commit containing this record after synchronizing
the local branch, confirming clean working tree and verifying remote tag target.
