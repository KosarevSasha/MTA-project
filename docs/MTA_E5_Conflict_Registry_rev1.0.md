# E5.1–E5.2 — Conflict Registry, DEV design rev 1.0

C1–C8 approved 06.12.2026. DB4/DB10: two tables, three conflict types,
SHA-256 lookup plus exact comparison, OPEN/UNDER_REVIEW/RESOLVED,
automatic reopening, append-only transition history, separate transaction,
explicit schema migration 1 -> 2. No FK on incoming event_id.

002 adds only tables, indexes and history append-only triggers. No historical
data rewrite. Hash index deliberately nonunique to allow collisions; service
must serialize lookup and insert with BEGIN IMMEDIATE and compare exact
canonical identity. No AUTOINCREMENT added; integer PK follows DB4. Existing
server accepts schema 0/1/2 for this additive-only intermediate DEV step.
Conflict handling remains E4 (503). E5 integration must explicitly establish
schema compatibility before enabling persistent conflict handling.

Service owns status/history atomicity, UTC formatting, monotonic last_seen_at
despite clock regression, safe payload policy and exact grouping. DDL checks
structural constraints and valid transition shapes, not current-state linkage
or authorization. History cannot be edited/deleted through ordinary SQL.
Direct manual changes are not a supported workflow. SYSTEM reserved.
UNCOMPARABLE remains 503 pending policy. Payload redaction and full identity
comparison must be reconciled without storing sensitive payment/auth data.
No PROD authorization; E3 deployment conditions remain.

## E5.3–E5.4 registration service

Trusted canonical v1 inputs only. Allowlist envelope and typed commercial data
fields; unknown extensions/free-form details are omitted, with redacted=true.
No raw request or authorization headers are stored. Identifiers and error codes
are assumed to contain contract values, not secrets; firmware review required.
Exact grouping is permitted only for complete allowlisted payloads. Redacted
payloads deliberately create separate records even for identical retries: exact
identity cannot be established from the persisted projection. This conservative
exception to grouping is a proposed privacy tradeoff for review before E5.5.
Hash is over the canonical safe identity tuple, not omitted secrets. Nonunique
hash index plus exact SQL comparison handles collisions. BEGIN IMMEDIATE
serializes registry updates, with the existing storage context committing before
return. Registration and initial/reopen history share one transaction. Clock
regression cannot lower last_seen_at. Status management API, commit-failure
injection, authentication and HTTP integration remain subsequent steps.

### Concurrent connection setup

Windows DEV regression exposed SQLITE_BUSY during concurrent PRAGMA journal_mode=WAL,
before BEGIN IMMEDIATE. Serialize WAL setup within the server process, verify the
returned mode, and release the setup lock before yielding the connection. Keep
SQLite transaction locking and existing timeout unchanged. The concurrency test
now synchronizes four workers with a bounded barrier. This is not a cross-process
lock; the existing single-server/maintenance-lock deployment restriction remains.

## C9 — approved 06.12.2026

Variant B: conflicts with redacted payloads are always registered separately,
even on identical retries. Confidentiality and exact identity take priority over
registry size. Registry growth monitoring is a future task. E5.3–E5.4 DEV
acceptance: commit c8df92f57fc909abd4ec559c21482e71ccbc4d21, 214 tests passed in 25.18s, Ruff and ty clean;
10 independent concurrent tests passed (80 registrations, no lost counts).
Windows DEV only; no PROD authorization. E5.5 remains pending.

## E5.5 — HTTP integration

The event handler exits and rolls back its commercial transaction before calling
Conflict Service. Confirmed EVENT_ID_CONFLICT only: HTTP 409 with generic v1
body {"detail":"Event ID conflict"} after registry commit and context exit;
no original payload or foreign device ID disclosed. Registry failure or
UNCOMPARABLE yields 503. Successful v1 responses remain unchanged. The verified
legacy schemas 0/1 remain usable for existing v1 accounting but conflict
registration is unavailable and returns 503; schema 2 required for E5 behavior.
This transitional compatibility choice and v1 error format require release
review against firmware and original API contract. HTTP test fixture now uses
explicit migration to schema 2. Injected deferred FK failure exercises actual
SQLite COMMIT refusal, alongside registry/history insert failures. Test-only
DDL is removed after each failure scenario. Session/sequence conflicts remain
E6/E7. No production deployment.

## E5.6 — internal conflict review service

Five internal functions: get_conflict, list_conflicts, get_conflict_history,
start_review and resolve_conflict. No HTTP routes or Monitor changes. Callers
must provide authenticated engineer identity in future integration; this layer
validates nonblank identity and reserves SYSTEM case-insensitively. Review
requires OPEN, resolution requires UNDER_REVIEW and nonblank note. Duplicate
or stale transitions are rejected rather than silently acknowledged. Each
transition and its history append share BEGIN IMMEDIATE and commit before
return. Transition timestamps are bounded by last detection and latest history;
last_seen_at remains a detection timestamp. List excludes payloads and notes,
uses optional device/status/type filters and stable descending timestamp/ID
ordering with limit 1–500 (default 100) and offset >= 0. Detail/history return
internal records; access control and safe presentation are future API tasks.
Offset paging is not a snapshot across requests. Schema 2 required. No change
to commercial records or device commands. E5.5 acceptance: 220 tests passed
in 25.66s, Ruff and ty clean on a00187da35e1e6c2d4a630a3e19dd6f89c6a75b6. E5.6 tests pending.

## E5.7a audit remediation F02/F05

Resolution requires explicit expected occurrence count and latest history ID
from an engineer's previously observed detail snapshot. Both are checked
under BEGIN IMMEDIATE; mismatches reject the transition without writes.
Detail and transition results include latest_history_id from the same SQL
snapshot. Future authenticated UI must pass the observed values, not refresh
them silently before submitting a resolution. Tests cover stale occurrences,
new review cycles, and full rollback of reopening on history insert failure.
F01/F04 remain a separate migration/HTTP package. F03 requires verified wire
identifier contracts. F06/F07 deferred. E5.6 acceptance: 240 passed in 32.12s,
30 targeted tests, Ruff and ty clean, on 59db33ce292e25e5adde639b02ba80f19c96c533. No PROD changes.

## E5.7b F01/F04

Migration 003 adds a BEFORE INSERT guard against replacement of existing history IDs,
including with recursive_triggers disabled. Migration 002 remains immutable.
Versions 2 and 3 retain registry functionality for transitional DEV compatibility;
version 3 required for final hardened deployment. The guard protects ordinary DML,
not privileged schema changes. HTTP compatibility tests cover versions 0–3.
E5.7a accepted: 243 tests in 28.57s; 33 targeted in 3.71s; Ruff and ty clean.
F03 remains open pending firmware contract verification. No PROD changes.

## F03 decisions C10–C16 approved 06.12.2026

Strict new-event field allowlist, no silent normalization before comparison,
legacy retry compatibility, agreed identifier formats, product/fault dictionaries,
no automatic historical rewrite, confidentiality in logs and API responses.
Firmware audit: ESP-MTA-001 commit 994b87399fd7f5145e5fceeadecf7075d20f587c;
FW01 unstable estimated timestamps on retry; FW02 key header and persistent 409
FIFO handling require firmware integration review. Physical firmware not verified.
E5.7b acceptance: 249 passed in 35.27s, six targeted, Ruff/ty and wheel checks clean.

## E5.7c.1

Shared v1 data field allowlist. BEGIN IMMEDIATE serializes existing-ID lookup and
new insertion. Existing events compare full canonical data before new-field policy;
identical historical retries remain acknowledged, conflicting retries retain E5/C9
behavior. New IDs with extra data fields receive 400 before any event INSERT.
No migration or historical rewrite. Unknown envelope fields, identifier formats,
value validation, log/API sanitization remain subsequent F03 tasks. No PROD changes.

## E5.7c.2 — identifier and dictionary policy

Approved identifier alphabet ASCII A-Z/a-z/0-9/_/-, length 1–32 device,
1–64 event/session/product/fault. Optional session may be null. New IDs only;
existing canonical retries retain previous comparison rules. Products use existing
products table, devices retain authorization and foreign key checks. No schema
change. There is no existing fault dictionary table. Transitional deployment
configuration MTA_FAULT_CODES is a comma-separated replacement list, with defaults
covering firmware and VirtualMTA codes. Invalid configuration fails closed (503)
for new fault events that require dictionary validation. NONE is reserved.
An active historical fault may still be cleared using its exact stored code,
even if retired or nonconforming; this intentionally preserves old fault recovery.
Historical events are not rewritten. Heartbeat and conflict payload identifiers,
logs and response sanitization remain E5.7c.3; shape alone does not guarantee
confidentiality. E5.7c.1 acceptance: 255 passed in 35.30s, Ruff/ty clean.
Production rollout requires inventory of configured and historical fault codes.

## E5.7c.3 — ingress and confidentiality hardening

E5.7c.2 DEV: 276 passed in 36.04s, 21 targeted, Ruff/ty clean.
Reject extra envelope fields and ambiguous heartbeat JSON. Heartbeat state values
match audited firmware; active_error must be NONE or configured fault code.
Conflict payload product/fault values checked against current dictionaries inside
registry transaction; invalid optional session removed, C9 prevents grouping.
Invalid mandatory identity fails registration (503), because schema FK requires
exact original ID; no migration or aliasing. Existing historical identical retries
remain accepted; extra top-level fields were never stored and now reject even on
retry. API errors no longer echo event ID (null) or Pydantic inputs. Successful ACK
still echoes event ID for compatibility. Request-path/infra access logs, privileged
operator free-text, valid-format secret strings and legacy stored data remain
limitations requiring deployment/firmware review; not a blanket DLP guarantee.
No PROD changes.

## E5.7c.4 — final audit remediation (pending DEV tests)

E5.7c.3: 283 passed in 41.73s, seven targeted in 1.93s, Ruff/ty clean.
F03.1: bound new quantity/price to signed SQLite INTEGER maximum before INSERT;
LOAD checks remaining integer headroom in the same transaction. SALE/UNLOAD
require integer stock. OverflowError rolls back and returns safe 400. Historical
comparison precedes new limits. This is a technical limit, not a capacity or
pricing policy; aggregate revenue overflow remains a reporting-stage concern.
F03.2: reject non-ASCII device credentials and non-ASCII operator usernames
before string compare_digest. Deployment keys must be ASCII. F03.3: safe monitor
DB failure logs and no untrusted device identifier in not-found response.
No migration or historical rewrite. Final acceptance awaits regression and wheel
checks; infrastructure logs, historical data, firmware and operator access remain
release gates. F06/F07 deferred as previously agreed. No PROD changes.
