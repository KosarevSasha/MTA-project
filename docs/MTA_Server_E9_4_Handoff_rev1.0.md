# MTA server development — E9.4 handoff rev 1.0

2026-12-08. Repository KosarevSasha/MTA-project. Server feature/v1.6-diag.
Runner engineering/test-runner, archive 014 head 812c19c9d4bd5f2ea7202dfbb6a476062e7c9020.
Chief engineer Alexander approves architecture before implementation.
Next task: design E9.4 CLI and actual engineer authorization; no implementation
before architectural decisions are agreed. Do not reopen accepted decisions
without a documented defect or explicit approval.

## Authoritative documents to read
- docs/MTA_E9_Stock_Correction_Architecture_rev1.0.md (SC1–38)
- docs/MTA_E9_3_Service_Architecture_rev1.0.md (SC39–45)
- docs/MTA_E9_3_Inventory_Architecture_rev1.0.md (SC46–52)
- docs/MTA_E9_3_IS02_Acceptance_rev1.0.md (SC53–59 evidence/acceptance)
- docs/MTA_E9_3_Correction_Service_Architecture_rev1.0.md (SC60–67)
- docs/MTA_E9_F04_Migration_010_rev1.0.md (SC68–73)
- docs/MTA_E9_F04_F05_Acceptance_rev1.0.md
- docs/MTA_E9_3_CS01_rev1.0.md
- docs/MTA_E9_3_CS01_Final_Audit_rev1.0.md
- docs/MTA_E9_3_CS01_Acceptance_rev1.0.md
Read actual sources and verify current branch heads before any new changes.

## Accepted state
E8 accepted; E9.0 baseline, E9.1 architecture, E9.2 migration 009 accepted.
Migration 010 WITHOUT ROWID accepted; E9-F04/F05 closed.
IS-01, IS-02, CS-01 accepted within tested scope; E9-F06 closed.
CS-01 tested target fc826d57a20c698a200d99df58c0a78828ec72d5:
867 tests per environment, 3468/3468 executions, 16/16 checks, INT-039 PASSED.
INT-038 FAILED only ty, archived unchanged alongside INT-039 in archive 014.
Independent verification 48057101741, 152/152 members, audit 48058109159 PASSED.
No production deployment or schema 9/10 HTTP admission.

## Core invariants
Operational mta.db and diagnostic mta_diag.db independent.
Server correction only aligns inventory to physical count; does not change
ESP/NVS/FIFO, issue hardware commands or invent events/sales. ACK after commit.
History append-only. UUIDv4 independent of clock, exact retry identity including
operator; ID lookup before CAS. Absolute quantity with expected quantity/revision.
Common Inventory Service owns quantity/revision/high-water timestamp mutation.
Correction Service owns history, transaction, validation, replay. No direct
UPDATE inventory from correction service. Both history and stock rollback together.
CS-01 only schema 10 and trusted DEV/TEST callback. Callback is not authentication.
No default grant, CLI, HTTP or PROD adapter.

## E9.4 design priorities
SC13/23 trusted individual OS identity, no arbitrary operator_id CLI input;
mere SSH access or shared account insufficient. Explicit authorized environment
and canonical existing DB path, no create/migrate or automatic PROD access.
PREVIEW read-only, APPLY full immutable parameters + reauthorization + CAS.
HISTORY original record, exact retry same correction_id on uncertain outcome.
CLI generates/displays UUID before mutation; status and exit-code contract,
safe confirmation workflow and audit trail to be agreed.
CS-D01 OS identity and binding; CS-D02 file identity, schema validation interface
(private migrations helpers currently used), transaction lock time and path
resolution failures; CS-D03 full Event Service concurrency and uncertain commit
replay at E9.6; CS-D04 separate schema 10 MTR matrix/admission approval.
SC20 engineering procedure: remove MTA from commerce, finish payments/mechanics,
reconcile FIFO/NVS/physical/server; do not delete unconfirmed FIFO merely to match.
E9.5 targeted tests, E9.6 concurrency/atomicity, E9.7 audit, E9.8 acceptance/tag.

## MTR discipline
Read runner engineering/docs/MTR_Architecture_v1.0_MVP.md and acceptance docs.
Separate exact target and runner SHAs; separate allowlist commit, one new
immutable request JSON per request commit; L4 Linux/Windows x HTTP schemas 6/8.
4 parallel jobs max, 20 min timeout, 3 corrective iterations per defect,
2 infrastructure retries, no relaxing criteria or rewriting history.
Machine report PASSED required, not just worker success. Independently verify
original ZIP/file digests and archive exact JSON + passport + conclusion;
append-only audit; chief engineer accepts. S1 artifacts subject to 30-day retention.
MTR extension for schema 10 and HTTP admission require separate approval.
Never touch FirstVDS PROD or secrets without explicit separate authorization.
