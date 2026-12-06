# MTA Server v1.6-DIAG — E5 DEV acceptance rev 1.0

Date: 2026-12-06
Branch: feature/v1.6-diag
Tested code commit: cd6354cf4a15f9aecff06185506be976f4711b85
Previous milestone: v1.6-diag-e4-complete.
Scope: Windows DEV, API v1, operational conflict registry, schema 3.
Status: DEV acceptance tests passed; not production deployment approval.

## Acceptance evidence

User-provided terminal screenshots, 2026-12-06:
- Targeted tests/test_e5_final_audit.py: 10 passed in 2.35s.
- Full pytest regression: 293 passed in 36.14s.
- Ruff: All checks passed.
- ty: All checks passed.
- Wheel build: mta_project-0.1.0-py3-none-any.whl successfully built.
- tests/check_migration_wheel.py: Wheel resource smoke test passed.

Environment: Windows, Python 3.14.8, pytest 9.1.1.
Tests executed by project engineer; results reviewed from screenshots, not independently rerun by reviewer.

## Accepted scope

E5.1–E5.7: conflict registry design, operational migrations 002 and 003,
transactional registration, SHA-256 grouping with exact comparison and
C9 redaction behavior, HTTP 409 only after successful conflict commit,
engineering lifecycle and immutable transition history, stale resolution
protection, rollback on reopen failure, new-event field and identifier policy,
dictionary validation, historical retry compatibility within documented limits,
heartbeat and HTTP error hardening, integer storage protection, authentication
and application-log hardening.

F01, F02, F04, F05 and final F03.1–F03.3 fixes accepted in tested scope.
F03 accepted within application DEV scope with residual limitations below.
Decisions C1–C16 recorded in MTA_E5_Conflict_Registry_rev1.0.md.
Migrations 001–003 unchanged during final fixes; schema 3 required for hardened deployment.
HTTP compatibility for schemas 0–3 was verified during E5.7b.

## Deferred work and release gates

- F06: indexed conflict filtering performance, Monitor 2.0.
- F07: registry growth and disk/resource monitoring.
- FW01: immutable event timestamps across FIFO retries.
- FW02: device authorization and persistent HTTP 409 handling.
- Before deployment: verify actual firmware, configured ASCII device credentials,
  fault dictionary, historical data, legacy active faults, HTTP error/ACK compatibility,
  Uvicorn and infrastructure logs, and schema 3 migration on a verified backup.
- Historical data is not automatically rewritten. Historical ACKs and exact legacy
  fault-clear values retain documented compatibility exceptions. Extra envelope
  fields are rejected; unsafe mandatory conflict identities may produce HTTP 503.
- Identifier syntax and allowlists do not constitute general secret detection.
  Future authenticated operator APIs and free-text comments require separate review.
- Aggregate revenue overflow and business bounds belong to reporting/accounting design.
- Production FirstVDS not modified or tested during this acceptance.
- No claim of comprehensive confidentiality, stress-test coverage or production readiness.

## Checkpoint

The acceptance document is documentation-only. Create annotated tag
v1.6-diag-e5-complete on the commit containing this record after synchronizing
the local branch and verifying the working tree and remote tag.
