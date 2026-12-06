# E7 Event Sequence — rev 1.0

SE1–SE22 approved 2026-12-06. E6 checkpoint 52df891; 319 DEV tests.
DB1/DB4/DB5 and API v2 P2: event_seq integer 1..9999999999; canonical ID
device_id + '-E' + ten digits; boot_id 32 lowercase hex; boot_seq 1..2^53-1;
uptime_ms 0..2^53-1. V1 limits remain unchanged. V2 validation must reject
bool and numeric strings before SQLite affinity conversion.

E7.2: schema 5 adds api_version (default 1), event_seq, boot_id, boot_seq,
uptime_ms (legacy NULL). Cross-field checks enforce v1/v2 metadata completeness
and canonical stored v2 ID. Partial unique index per device. Gap table retains
original inclusive bounds, source event and closure metadata. Source must be
same device and sequence seq_to+1; overlap, deletion and identity edits refused.
Automatic RECOVERED uses closed_at without operator fields; RESOLVED requires
operator and note. Status transitions and recovery counts belong to E7.3/4,
not SQL alone. No separate max or recovery counters. No inferred legacy numbers.
No time-field migration until E8. V2 ingestion not enabled.
Conflict registry schema compatibility extended to 5; v2 payload support
and sequence conflict policy deferred to E7.5. Canonical ID rules imply a
different ID for the same sequence is noncanonical; conflict classification
before rejection must be explicitly tested in E7.5.

Tests preserve existing columns via integrity.differences, not equality of
snapshots with newly added columns. No changes to migrations 001–004.
No PROD changes. DEV execution pending.

### Migration authorizer correction

DEV sequence fixture failed during migration 005 with SQLite not authorized
(25 setup errors, two tests passed). ADD COLUMN CHECK invokes internal
PRAGMA main.quick_check(events), reproduced on a disposable SQLite database.
Permit only that read-only pragma; other PRAGMAs and transaction control
remain denied. SQL migration files unchanged. Add regression verifying the
ALTER succeeds inside the transaction, unsafe pragmas and COMMIT fail, and
rollback restores original schema and data. Expected full regression 347.

## E7.3 — sequence manager

E7.2 DEV accepted: 347 passed in 61.44s; 28 migration tests in 4.33s;
12 HTTP compatibility tests in 18.95s; Ruff/ty and wheel checks passed.
SequenceMetadata validates strict integer types and boot metadata boundaries.
plan_sequence reads existing sequence and maximum before event insertion;
FIRST/NEXT/GAP/LATE/OCCUPIED classification. record_sequence verifies the
inserted source and unchanged previous maximum, then creates one gap row.
Caller owns BEGIN IMMEDIATE, event insertion, commercial effects, commit and
rollback. SQLite in_transaction checks cannot prove the transaction mode;
caller contract must enforce it. No API v2 endpoint or commercial integration.
Late events do not update gap status until E7.4. Occupied classification does
not yet compare payloads or register conflicts (E7.5). No migrations changed.
21 new tests expected; full regression 368. DEV execution pending.

## E7.4 — gap recovery and engineering resolution

E7.3 DEV accepted: 368 passed in 60.68s; 21 targeted in 1.32s; Ruff/ty passed.
Late accepted events update OPEN/PARTIAL to PARTIAL/RECOVERED in the caller
transaction. Counts are derived from events; RESOLVED keeps original closure
metadata even after full recovery. Single-number gaps go directly to RECOVERED.
resolve_gap accepts only OPEN/PARTIAL, requires nonblank operator and note,
rejects closure before detection and does not change commercial data. Caller
must supply trusted server time, authorize engineer and own BEGIN IMMEDIATE.
Read helpers provide device-scoped paginated results and per-gap progress.
No external operator endpoint, no schema changes; direct SQL status changes
are not fully protected by schema 5. Eight new tests; expected total 376.
DEV execution pending.

## E7.5.1 — internal v2 canonicalization

SE23–SE30 approved. E7.4 DEV: 376 passed in 59.71s; 29 targeted in 2.40s;
Ruff and ty clean. Add canonical_v2, canonical_stored_v2 and compare_v2 for
known-time schema-5 events. Include boot and sequence metadata, exclude server
receipt time; preserve v1 functions. Safe noncanonical incoming IDs can be
compared but stored v2 IDs must be canonical. Cross-version comparison is not
identical. No wire API, no conflict registry changes or acceptance of new v2
events yet. Unknown-time semantics deferred to E8. Original API v2 specification
was not available for reinspection; this is an internal representation only.
Sixteen new test cases expected (392 total); DEV execution pending.

## E7.5.2 — read-only identity classification

E7.5.1 DEV accepted: 392 passed in 60.38s; 44 normalizer tests in 0.15s;
Ruff and ty clean. classify_v2 uses safe canonical incoming payload, then
Event ID, then occupied sequence, then canonical format (SE26–SE29).
Uncomparable history is not classified as an ordinary conflict. NEW returns
a sequence plan, not permission to ACK; business validation and projection
consistency checks remain caller duties. Authentication and structural wire
validation must precede invocation. No writes, no commit, no HTTP endpoint.
Original and incoming canonical payloads are internal only; must not be logged
or returned to clients. Durable registration/redaction deferred to E7.5.3/4.
13 new cases expected, 405 total. DEV execution pending.

## E7.5.3–4 — durable classified conflicts and safe payloads

E7.5.2 DEV: 405 passed in 62.91s, 13 targeted in 1.92s, Ruff/ty clean.
Extend existing registry to known-time v2 payloads with version-specific identity
limits and validated sequence metadata. Existing data allowlist retained;
unknown fields redacted and incomplete payloads not grouped. V2 source and
classification rechecked under independent registry transaction. Caller must
end classification transaction before persistence. No HTTP endpoint or ACK.
V2 SESSION_CONFLICT and new event types deferred to commercial integration;
legacy v1 registry behavior unchanged. Seven added tests, expected total 412.
DEV execution pending; no migrations or PROD changes.

## E7.5.5 — cross-version and registry integration

E7.5.3–4 DEV: 412 passed in 62.01s; 7 targeted in 2.35s; 40 registry/confidentiality in 9.07s; Ruff/ty passed.
Fix v1 historical lookup to retain version metadata (including sale session lookup),
so a v2 source cannot be falsely acknowledged as v1. Registry supports mixed
version session conflicts when a matching sale exists. Add 13 integration cases
covering concurrency, collision, reopen, deferred FK commit failure, stale
classification priority, reverse version collision, malformed metadata, long
identifiers, accounting snapshots and schema gate. Expected total 425.
Schema gate test deliberately alters only the disposable migration ledger.
No API v2 endpoint, no changes to SQL migrations, no production deployment.
DEV execution pending; full commercial v2 integration remains deferred.

## E7.6 — concurrent and failure testing

E7.5 DEV accepted: 425 passed in 64.72s; 13 targeted in 2.65s; Ruff/ty passed.
Twelve new cases: three repeated concurrent contiguous deliveries, concurrent
gap discovery, concurrent recovery, resolution race, gap INSERT/UPDATE failure
with retry, deferred FK commit failure with retry, independent devices,
reopening database connection, mixed historical v2 SALE and incoming v1 SALE.
All use disposable schema-5 databases and caller-owned BEGIN IMMEDIATE.
Sequence tests use synthetic event insertion, not a production v2 ingestion
pipeline. Mixed SALE test uses actual v1 Event Service against a synthetic
consistent v2 projection. No production code or migration changes.
Expected regression 437; DEV execution pending.

## E7.7a — schema 6 integrity guards

E7.6 DEV: 437 passed; 12 targeted; 70 repeated concurrent cases; Ruff/ty clean.
Add migration 006, without rewriting 001–005. V2 events reject UPDATE, DELETE
and replacement INSERT; gap INSERT and UPDATE validate lifecycle and progress;
terminal closure metadata immutable. Migration rejects inconsistent existing gap
progress, and schema-6 startup inspection checks it. Existing v1 history is not
made immutable by this migration. Direct event INSERT without the sequence
service can still bypass gap creation/progress updates: caller transaction remains
required; startup detects inconsistent recorded gaps, not all omitted gaps.
SQL triggers are not a security boundary against privileged DDL. Corruption
fixtures deliberately drop the relevant trigger on disposable DBs only.
Schema 5 remains supported. Expected 450 tests (11 new guards, 2 HTTP cases).
DEV execution pending; no deployment. F04–F06 remain E7.7b.

## E7.7b — service integrity corrections

E7.7a DEV: 450 passed in 74.85s; 11 guards in 2.93s; 150 migration/startup
cases in 51.48s; Ruff/ty and wheel checks passed.
F04: use shared classification helper and recheck plan kind and absent existing
ID after insertion; caller must roll back on failure. F05: recheck occupied
sequence for incoming v2 SESSION_CONFLICT inside registry transaction.
F06: automatic closure time is max(now, detected_at); manual resolution retains
strict chronology check. Ten new test cases expected (460 total).
No schema changes; migration failure on inconsistent history remains a separate
acceptance requirement. DEV execution pending; no deployment.

## E7.7c — repeat audit and acceptance tests

E7.7b DEV: 460 passed in 77.31s; 10 targeted in 2.28s; 95 sequence tests
in 14.96s; Ruff/ty passed. Review confirms F01–F06 corrections within the
service contract. Schema 5 gap identity, overlap and delete guards complement
schema 6 progress, terminal closure and v2 event guards. Direct insertion
outside the sequence service is not a supported ingestion path; privileged
DDL and disabled constraints are outside the SQL guard threat model.
Add four packaged migration 5→6 tests: three inconsistent states rejected,
one consistent partial gap preserved, with backup and ledger verification.
Expected total 464; DEV execution pending. No new schema or service changes.
Final acceptance and tag pending test evidence. API v2 integration, full
protocol reconciliation and production deployment remain outside this acceptance.
