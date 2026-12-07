# E8 — Event time semantics, rev 1.0

2026-12-06. TM1–TM30 approved in working discussion. Baseline E7: 464 tests.
E8.2.1–2: schema 7 rebuilds events, sales, device_errors; adds inventory.updated_at.
Historical created_at copied exactly into device_time; received_at and updated_at NULL.
Fault status derived from clear_event_id. Existing columns preserved by Integrity Manager;
new backfill verified before ledger commit. Both AUTOINCREMENT high-water marks retained.
All E7 triggers restored; reference schema independently replayed without data copy.
Server startup deliberately refuses schema 7 until service adaptation. No PROD changes.
Pending: full MT01–MT22 tests; strict calendar validation, receipt insertion requirements,
chronology across differing timestamp formats, monitor and fault service adaptation.
Interim SQL fault chronology retains original lexical rule to preserve legacy data;
semantic chronology is not yet implemented. Schema 7 is not production-ready.

E8.2.3 initial test package: pin legacy service fixtures to schema 6, test full
packaged migration through 7, startup refusal, historical data and counters,
unknown sale/fault times, E7 guards and injected backfill failure rollback.
Additional MT coverage and audit remain pending. No runtime service changes.

E8.2.3 first DEV run at e44310c: Ruff/ty passed; 16 targeted in 5.63s,
170 migration/startup in 54.85s, 480 full in 92.65s, fresh wheel smoke passed.
E8.2.4 static comparison: all ten E7 trigger definitions match 005/006 exactly
in both 007 scripts. Seven additional cases cover populated closed faults,
conflicts and all gap states, empty-table high-water marks, rebuild and COMMIT
failure with retry and no-op. Expected total 487; execution pending.
Legacy lexical chronology and receipt enforcement remain service adaptation
work; schema 7 remains blocked for operational API. No PROD changes.

E8.2 accepted in DEV storage scope at 9de91d2: Ruff/ty passed, 7 final
cases in 2.86s, 23 targeted in 9.06s, 487 full in 90.84s.
E8.3 adds strict calendar parsing, UTC serialization, nullable normalization,
server receipt capture, instant comparison and per-record high-water helper.
Existing v1/display conversions untouched. New helpers not wired into services yet.
32 unit cases expected; full total 519 pending DEV verification.
The high-water helper must be used under the caller transaction, not as a global clock.

E8.3 DEV accepted at 8a755d0: 32 targeted in 0.10s, 519 full in 90.77s,
Ruff/ty passed. Explicit hour 24 rejection added to strict parser.
E8.4 internal v2 canonical representation supports JSON null occurrence time;
strict known-time parsing, schema-7 device_time agreement, receipt excluded.
Classifier and conflict registry support nullable v2 time and schema 7.
Legacy v1 canonical/wire rules unchanged. Known-time E7 canonical bytes checked
for representative ordinary timestamps; formerly permissive invalid v2 dates
are now uncomparable, and early-year formatting is fixed-width.
17 new cases expected (536 total); DEV tests pending. No API v2 publication,
no business service adaptation or schema-7 startup enablement yet.

E8.4 DEV accepted at 37937ff: 17 targeted in 2.64s, 189 service cases in
29.26s, 536 full in 93.04s, Ruff/ty passed.
E8.5.1–3: v1 service captures receipt once, persists schema-7 occurrence and
receipt, and shares caller-owned commercial projection with future v2 ingestion.
Inventory high-water timestamp updated atomically; duplicate/conflict unchanged.
Sale projection verification supports null v2 occurrence and matching receipts.
Eight new cases expected (544 total). Internal v2 projection test is not a full
v2 ingestion path; caller must validate identity, business data, sequence and ACK.
Fault and monitor adaptation pending; schema 7 startup remains blocked.

E8.5.1–3 DEV accepted at 845e065: 8 targeted in 2.23s, 544 full in 94.49s;
Ruff/ty passed. E8.5.4 schema-7 fault projection uses status, supports nullable
occurrence and semantic chronology. Legacy branch unchanged. Heartbeat and
legacy-code clear validation use status on schema 7. Active fallback uses
error_id descending (registration order), not fabricated calendar time.
Nine new cases expected (553 total); execution pending. The legacy lexical
SQL chronology CHECK in 007 can still reject semantically valid mixed-format
historical timestamps; this requires a separate corrective migration or
approved schema change before schema-7 API enablement. No history rewritten.
Full v2 fault identity and sequence policy remain deferred to protocol integration.
Monitor adaptation pending. No PROD changes.

E8.5.4 DEV accepted at 44b9c92: 9 targeted in 4.02s, 17 commercial in
5.08s, 553 full in 99.45s, Ruff/ty passed. E8.5.5 adds an internal opt-in
extended Monitor view with nullable times, explicit fault status, full revenue
and unknown-time subtotals, and a consistent read transaction. Existing v1 route
and response fields/order remain unchanged; extended view uses registration order.
Calendar-period reporting deferred; unknown sales are not assigned dates.
Five new cases expected (558 total). E8-F01 remains blocking for schema-7 API.

E8.5.5 DEV accepted at 528365a: 5 targeted in 1.72s, 22 commercial in
5.21s, 558 full in 97.38s; Ruff/ty passed. TM31–TM36 approved.
008 rebuilds only device_errors, retains status, indexes, FK and high-water.
Canonical fixed-width UTC pairs retain exact SQL order CHECK. Mixed formats
are checked by Time Utils in the service and schema-8 inspection/migration;
raw SQL mixed-format writes can bypass chronological validation until inspection.
Historical malformed or reversed timestamps cause migration refusal, not repair.
Schema 8 remains API-blocked. Old migration tests pinned to their target;
commercial tests advance to 8. Five initial targeted cases; additional migration
failure and concurrency tests pending. No production changes.

Six additional E8.5.6 cases: migration preservation with populated/empty fault
history, malformed historical time refusal, rebuild and COMMIT rollback, schema-8
startup refusal. Expected 11 targeted new cases, 569 total; execution pending.
Concurrency and consistent monitor snapshot tests still pending.

008 DEV accepted at 1326e8c: 11 targeted in 5.32s, 27 commercial in 7.92s,
569 full in 109.51s, Ruff/ty and fresh wheel smoke passed.
CT01–CT10: concurrent duplicates, last stock, load/unload, thread-local clock
regression, fault lifecycle race, forced WAL reader/writer interleaving,
full revenue beyond history limit, COMMIT refusal and retry, inspection of
malformed/reversed mixed-format history. Eleven new cases (CT10 parameterized),
580 expected total. Tests only, runtime unchanged, DEV execution pending.
Schema 8 remains API-blocked; no PROD changes.

E8.5 DEV accepted at 12094f4: 11 CT cases in 3.78s, 38 commercial in
11.46s, 60/60 repeat concurrency runs, 580 full in 105.97s, Ruff/ty passed.
E8.6.1 audit of v1 routes and Monitor HTML found status inference from cleared_at.
Add optional include_fault_status to authenticated monitor route, default response
unchanged; legacy schema computes status from cleared_at. HTML opts in.
HTTP test fixture gains --http-schema 6/8 (default 6); schema 8 startup remains
blocked in this package, so use default until next stage. Explicit inventory
column lists in cross-device fixtures. Two new tests, expected 582 total.
No deployment; further compatibility audit and startup enablement pending.

E8.6.1 DEV accepted 2026-12-07 at a1011ae: 91 targeted in 19.55s,
582 full in 109.70s; Ruff/ty passed (engineer console screenshots).

## E8.6.2–3 — schema 8 DEV admission

TM37–TM44 approved by project engineer 2026-12-07:
- TM37: retain operational schema support 0–6.
- TM38: keep intermediate schema 7 blocked.
- TM39: admit schema 8 for DEV tests after static review.
- TM40: preserve existing successful API v1 response contract.
- TM41: run full regression separately with HTTP schemas 6 and 8.
- TM42: verify persisted time fields, idempotency, inventory and fault lifecycle through HTTP.
- TM43: no automatic DB migration at startup.
- TM44: E8 DEV acceptance does not authorize PROD deployment.

Static review covered startup, storage, API v1, event/fault/heartbeat/monitor
services, registry, normalization/classification, validation, migration inspection,
008 chronology constraints and relevant HTTP fixtures/tests and Monitor template.
No additional blocking incompatibility identified in reviewed paths; this is not
proof of absence of defects. Keep historical migration scripts unchanged.
Schema 8 added to startup allowlist; schema 7 remains blocked. Startup test now
expects schema 8 readiness without DB mutation. No automatic migration added.
Expected baseline 582 cases per HTTP schema; dual regressions and explicit HTTP
time-field coverage pending. API v2 publication, Linux/PROD gates remain open.
This DEV branch must not be deployed to FirstVDS. No PROD changes authorized.

## E8.6.4–5 — dual regression and explicit HTTP time tests

DEV evidence at 6b3b054 (engineer screenshots, 2026-12-07): Ruff/ty passed;
21 startup cases in 3.80s; 52 API cases on schema 8 in 5.17s. Full regression
582 in 115.03s (HTTP schema 6), 582 in 108.81s (HTTP schema 8), according to
agreed run order; final screenshots show totals, not command lines. TM41 passed.
HT01–HT10 add explicit HTTP checks for normalized occurrence, server receipt,
sale projection, retry, unload, conflict, failed sale, fault status/chronology,
late delivery and Monitor nullable times. Tests exercise both schemas; HT10
seeds v2 history only in disposable schema 8 for read compatibility, not v2
HTTP ingestion. No runtime or migration changes. Expected 592 full cases per
HTTP schema, DEV execution pending. TM42 acceptance pending; no PROD changes.

## E8.7.1a — final audit remediation

DEV at c68c053: HT01–HT10 passed on schemas 6/8 (2.49s/4.05s);
Ruff/ty passed; full regressions 592 each (113.16s/111.87s, agreed
run order, screenshots show totals). F02/F03 remediation approved 2026-12-07.
F02: delegate legacy UTC formatting to fixed-width format_calendar_time.
F03: retain raw v1 calendar text through API to Event Service; strict parse
and equality with model instant required for new events and conflict handling.
Existing identical canonical repeat retains legacy behavior after consistency
checks, if accepted by the existing request model; no raw historical wire
representation is available. Malformed nonidentical requests cannot write
commercial data or conflict registry. Historical rows and migration scripts
unchanged. Already malformed stored timestamps are not repaired; cross-platform
historical canonical fingerprints and full v1/v2 compatibility remain review
items. Direct trusted service calls without raw text retain their existing contract.
13 new cases (8 HTTP/service, 5 formatter), expected 605 per full regression.
DEV tests pending. No production authorization or changes.

## E8.7.1b–3 — final DEV evidence and acceptance

At 0a086c0: Ruff/ty passed; Time Utils 37 in 0.11s and repeat 0.10s;
HTTP time package 18 on schema 6 in 3.37s and 18 on schema 8 in 4.64s.
Full regression 605 on each HTTP schema (109.27s / 113.60s, agreed run
order; final screenshots show totals). Fresh wheel build and resource smoke
passed on 2026-12-07. F02/F03 closed within tested Windows DEV scope.
See MTA_E8_Acceptance_rev1.0.md for scope, limitations, deferred work and
checkpoint procedure. No runtime changes in this documentation commit.
