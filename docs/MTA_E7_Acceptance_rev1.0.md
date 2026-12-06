# MTA E7 — DEV acceptance record, rev 1.0

Date: 2026-12-06. Branch: feature/v1.6-diag.
Tested commit: 79007b8b77c39e9eb91bde3bc66db8fcc6dfb023. Operational schema: 6.
Status: DEV acceptance pending final rebuilt-wheel smoke check and checkpoint tag.

## Scope
E7.1 architecture SE1–SE30; E7.2 migration 005; E7.3 sequence planning;
E7.4 gap lifecycle; E7.5 normalization, classification and conflict registry;
E7.6 concurrency and failure tests; E7.7 audit and corrections via migration 006
and service hardening. Migrations 001–005 retained.

## Evidence (operator Windows DEV screenshots)
- Python 3.14.8, pytest 9.1.1.
- Ruff and ty: all checks passed.
- Final migration tests: 4 passed in 1.29s.
- Full regression: 464 passed in 86.04s.
- Concurrent scenarios: 10 runs of 7 cases, 70/70 passed.
- Wheel build: successful. Resource smoke check passed before the latest build;
  repeat on the rebuilt wheel is required before tagging.
- Local HEAD and origin matched tested commit; working tree clean.

## Audit findings
F01 false gap progress, F02 closure metadata mutation, F03 v2 history mutation:
schema 6 guards tested. F04 plan revalidation, F05 conflict priority,
F06 automatic recovery clock regression: service corrections tested.
Migration 006 rejected three inconsistent schema-5 gap states and preserved
a consistent partial gap. History, ledger and backup snapshots verified.
Repeat static review found no new blocking defect in reviewed service paths;
this is not proof of absence of defects.

## Limits and deferred work
SQL guards are not a boundary against privileged DDL or disabled constraints.
Direct event INSERT outside the sequence service is unsupported: gap creation
and progress require the caller-owned transaction. SQL immutability applies
to v2 history; legacy v1 history is not made immutable by migration 006.
E7-D01 time semantics (E8); D02 cross-event boot metadata consistency;
D03 full v2 payload allowlist; D04 engineering authorization;
D05 commercial v2 integration; D06 load testing; D07 NVS reset procedure.
Full reconciliation with original API v2 specification remains outstanding.
No v2 HTTP publication, production deployment or production DB migration.
Repeated concurrency tests are not a production load test.

## Checkpoint
After successful fresh-wheel smoke check, synchronize this documentation-only
commit, confirm clean tree, create and push annotated tag
v1.6-diag-e7-complete, verify remote tag dereferences to the acceptance commit.
