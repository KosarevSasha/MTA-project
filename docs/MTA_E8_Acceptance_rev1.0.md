# MTA E8 — DEV acceptance record, rev 1.0

Date: 2026-12-07. Branch: feature/v1.6-diag.
Tested runtime commit: 0a086c09024f61b57ffd76c1de6b7388b9894299.
Operational schema: 8; HTTP regression fixtures: 6 and 8.
Status: Windows DEV accepted within tested scope; checkpoint tag pending.
No production deployment or production migration authorized.

## Scope
E8.1 architecture TM1–TM44 as recorded in working discussion and E8 notes;
E8.2 migration 007; E8.3 Time Utils; E8.4 internal normalization;
E8.5 commercial/fault/monitor adaptation, migration 008 and concurrency;
E8.6 v1 compatibility and HTTP tests; E8.7 audit, remediation and wheel.
Existing migrations 001–006 retained. Schema 7 stays blocked; startup
allowlist is 0–6 and 8. No automatic migration at startup.

## Evidence (operator Windows DEV screenshots)
Python 3.14.8, pytest 9.1.1.
- E8.5: 580 full, 60/60 repeat concurrency runs.
- E8.6.1 at a1011ae: 91 targeted, 582 full; Ruff/ty passed.
- At 6b3b054: 21 startup, 52 schema-8 API tests; 582 full on each HTTP schema.
- At c68c053: HT01–HT10 passed on both schemas (2.49s / 4.05s);
  592 full on each (113.16s / 111.87s).
- At 0a086c0: Ruff/ty passed; 37 Time Utils (0.11s, repeat 0.10s);
  18 HTTP/service time cases each (3.37s schema 6 / 4.64s schema 8).
- Final full regression: 605 each (109.27s schema 6 / 113.60s schema 8);
  1210 successful executions, not 1210 distinct tests. Full regression
  screenshot schema labels inferred from agreed run order.
- Fresh wheel: uv build --wheel --out-dir dist-e8-final; successful.
  tests/check_migration_wheel.py on mta_project-0.1.0-py3-none-any.whl:
  Wheel resource smoke test passed, including baseline, migrations 002–008,
  backup schema and empty pending plan. This is not a full installed-server test.

## Audit findings
E8-F01: schema-7 lexical fault chronology limitation addressed by 008 and
continued schema-7 startup refusal. Mixed-format raw SQL can bypass semantic
chronology until inspection; application validates writes.
E8-F02: fixed-width UTC formatter for early years; tested on Windows.
E8-F03: strict raw calendar validation for new v1 events and nonidentical
conflicts; legacy identical canonical repeats may pass if request model accepts
them. Service-level repeat test is not proof of HTTP acceptance of malformed
historical wire strings. Existing malformed rows are not repaired.
No additional critical defect identified in reviewed paths, not a proof of
absence of defects. Full verbatim TM1–TM36 traceability is not reconstructed.

## Deferred work / limitations
Proposed E8 register (carry forward for review):
- E8-D01 historical timestamp formats and cross-platform canonical fingerprints;
  E11 / API v2.
- E8-D02 full v2 HTTP ingestion with unknown occurrence; API v2.
- E8-D03 calendar ordering of mixed historical time formats; Monitor 2.0/reports.
- E8-D04 server clock jumps and heartbeat freshness; API v2 / Monitor.
- E8-D05 integer overflow protection for revenue aggregates; reporting.
- E8-D06 actual FirstVDS history and Linux validation before PROD.
Retain E7-D02–D07 and OPT-01–04; E7-D01 time semantics addressed in E8
within scope, remaining v2 integration tracked above.
No production load test, full Linux acceptance, real database rehearsal,
or v2 HTTP publication. Verify backup/restore without losing new events
and server resource limits before deployment. No automated migration at startup.

## Checkpoint
Synchronize documentation-only acceptance commit, confirm clean working tree
(exclude local build output from commits), create and push annotated tag
v1.6-diag-e8-complete, verify remote tag dereferences to acceptance commit.
Next development stage: E9 STOCK_CORRECTION, design before implementation.
