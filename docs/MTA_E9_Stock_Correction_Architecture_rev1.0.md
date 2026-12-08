# MTA E9.1 — STOCK_CORRECTION architecture, rev 1.0

2026-12-08. SC1–SC30 approved by chief engineer in four successive groups.
Basis: DB3/DB7 in MTA_Operational_DB_Architecture_rev1.0.md; approved E9 roadmap.
E9.0 L4 evidence: MTR-INT-028, target 3ce98e6958581e548748ac10b30c61ae253cc418, 2420/2420, archive 007;
formal E9.0 acceptance remains pending explicit chief engineer decision.
Architecture approval does not authorize implementation choices still open or PROD.

## Approved decisions SC1–SC7
- SC1: independent engineering operation to reconcile server accounting stock with physically established quantity. No fictitious commercial event.
- SC2: distinguish server, local ESP32/NVS and physical inventory. Change server only; no command to apparatus, NVS or FIFO.
- SC3: only inventory and stock_corrections change; events, sales, conflicts, gaps, faults, devices, products and mta_diag.db unaffected. No automatic conflict/gap resolution or revenue changes.
- SC4: absolute new_quantity and expected_old_quantity; compute delta, never accept independent delta.
- SC5: reject stale expected quantity; no automatic recalculation; ABA protection specified by SC10.
- SC6: caller transaction BEGIN IMMEDIATE; check correction ID, validate current stock and parameters, insert history and update inventory; success only after COMMIT, rollback on failure.
- SC7: immutable correction history; SQLite UPDATE/DELETE guards; erroneous correction compensated by a new correction, not editing history. Not protection against privileged DDL.

## Approved decisions SC8–SC14
- SC8: global correction_id idempotency; new ID applies after validation, identical retry returns already_applied, different parameters correction_conflict. Existing ID comparison precedes current quantity/revision checks; retries never restore old stock.
- SC9: UUID v4, generated and shown before changing operation; reuse ID on uncertain outcome.
- SC10: inventory.revision INTEGER NOT NULL DEFAULT 0; increment once per successful SALE/LOAD/UNLOAD/STOCK_CORRECTION, never on repeat, reject or diagnostics. Correction supplies expected_revision in addition to expected quantity. Migration zero is a baseline, not historical operation count. Clock-independent ABA protection.
- SC11: unchanged quantity returns no_change; no history, timestamp or revision update.
- SC12: mandatory reason_code and nonblank explanatory reason. Codes PHYSICAL_LOSS, DAMAGED_PRODUCT, INVENTORY_MISMATCH, NVS_RECOVERY, FIFO_RECOVERY, ACCOUNTING_ERROR, ENGINEERING_RECOVERY, OTHER.
- SC13: operator_id mandatory, derived from trusted authorization, never arbitrary CLI author argument. MVP OS authorization and constrained CLI execution; personal attribution, shared-account limitation. Exact implementation E9.4.
- SC14: applied_at server UTC inside transaction; not exact COMMIT instant. inventory.updated_at nonregressing per E8. No device time/boot/sequence metadata.

## Approved decisions SC15–SC21
- SC15: table stock_corrections (14 fields), no stored delta:
  - mandatory correction_id TEXT PK, device_id TEXT, product_id TEXT,
    old_quantity INTEGER, new_quantity INTEGER, old_revision INTEGER,
    new_revision INTEGER, reason_code TEXT, reason TEXT, operator_id TEXT,
    applied_at TEXT.
  - nullable related_conflict_id INTEGER, related_gap_id INTEGER, notes TEXT.
- SC16: service and SQL enforce identity, integer/nonnegative stock and revisions, changed quantity, new_revision = old_revision + 1, allowed reason, nonblank author/reason, FK, immutable history; reject integer overflow atomically.
- SC17: optional existing conflict/gap references for same device; both permitted, multiple corrections may refer to same record; no status modification.
- SC18: no automatic correction from heartbeat, snapshot, monitor, diagnostic/report or analysis; authorized engineer decides.
- SC19: PREVIEW read-only shows quantity, revision, time and device/product; APPLY reauthorizes and checks complete request and current stock/version. Exact CLI syntax deferred.
- SC20: locally remove apparatus from commerce; finish payments/mechanical cycles; inspect NVS/FIFO, process outstanding events or document impediment; physical count and three-stock reconciliation; preview, apply, verify, prevent double accounting, return to operation only after checks. No FIFO deletion merely to reconcile. Local recovery separately agreed per DB7.
- SC21: applied, already_applied are success; correction_conflict, stale_inventory, no_change, inventory_not_found, invalid_parameters, invalid_reference, access_denied, storage_error are failures. Uncertain outcome: retry original ID and parameters, not a new ID. Exact CLI exit codes/output deferred.

## Approved decisions SC22–SC30
- SC22: services/stock_correction.py; common inventory update function/module for quantity, revision and updated_at; caller owns transaction and history; no COMMIT or event creation by inventory helper. Event Service, CLI, authorization, Time Utils, storage and migration retain separate responsibilities.
- SC23: engineering-specific authorization before database write; device key, Monitor login or SSH access alone not sufficient; unauthorized CLI users denied access. OS identity/permission mechanism audited and designed E9.4.
- SC24: unambiguous DEV/TEST/PROD and DB path; unknown environment, missing DB or unsupported schema rejected; no DB creation or automatic migration; PROD separately authorized.
- SC25: migration 009_stock_corrections adds inventory.revision zero, correction table, lookup indexes, immutable history triggers, migration/integrity support. Preserve existing rows, quantities and time; migrations 001–008 untouched.
- SC26: existing startup compatibility 0–6 and 8; 7 blocked; 9 blocked until all stock mutation paths adapted and admission approved. Correction unavailable on 0–8. Old server must refuse unsupported schema.
- SC27: existing successful API v1 responses and wire contract unchanged; no ESP32/Vendista changes. Future v2 uses shared inventory mechanism; v2 HTTP not implemented in E9.
- SC28: read-only correction history via authorized CLI; Monitor 2.0 display later; current Monitor unchanged.
- SC29: SC-T01 migration, T02 preservation, T03 success, T04 invalid parameters, T05 idempotency, T06 ID conflict, T07 stale quantity, T08 stale revision/ABA, T09 concurrency with commercial events, T10 atomicity/COMMIT failure, T11 authorization, T12 immutable history, T13 CLI preview/apply, T14 old schemas, T15 wheel/resources. Counts determined by implemented cases. Final L4 proposed/approved requirement: Ubuntu 26.04 and Windows 2025 x HTTP schemas 6/8/9, six jobs, at most four parallel. MTR expansion requires separate approved design and self-tests; do not silently change current runner contract.
- SC30: all SC approved; migration and preservation, service, CLI/auth, idempotency, concurrency/atomicity, compatibility, L4 zero failures/errors/skips, wheel, archived MTR evidence, audit, acceptance record and chief engineer approval before tag v1.6-diag-e9-complete. No PROD authorization.

## Open implementation details
E9.2: exact DDL, FK/device scope, guard against INSERT OR REPLACE bypass,
legacy inventory storage-class validation, revision overflow, all mutation paths,
migration backfill checks, schema reference/manifest and fixtures.
E9.3: exact canonical retry parameters and validation priority, inventory helper.
E9.4: trusted operator identity, environment binding, CLI syntax and exit codes.
MTR schema-9 extension: separate agreement; existing matrix remains until approved.
No source code or migration changes in this architecture record.
