# E6 — sale session scope, rev 1.0

Approved D1–D8, 2026-12-06. E5 checkpoint b2b52e0, 293 tests passed.
E6.2 migration 004 replaces global UNIQUE(session_id) with
UNIQUE(device_id, session_id), preserves all other sales columns, FK, index,
explicit sale IDs, and AUTOINCREMENT high-water mark including empty sales.
The independent schema reference omits data copying. Migration 001–003 unchanged.
Supported runtime schemas 0–4; conflict registry accepts 2–4.
E6.2 changes DDL only; same-device duplicate session still follows existing HTTP
400 path until E6.3 integrates SESSION_CONFLICT. Legacy global uniqueness remains
on schemas 0–3. No automatic migration or PROD changes.
E6.3 will prioritize Event ID comparison, then check sale session under
BEGIN IMMEDIATE, record SESSION_CONFLICT separately after rollback, and emit
409 only after registry commit. E6.4 concurrency/failure tests; E6.5 acceptance.

## E6.3 — session conflict integration

E6.2 DEV accepted: 296 passed in 38.90s, seven targeted in 9.12s,
Ruff/ty and wheel checks passed. For new validated SALE events, lookup
(device_id, session_id) under BEGIN IMMEDIATE before INSERT. Existing Event ID
comparison takes precedence. Original event obtained by sales.event_id; missing,
inconsistent or uncomparable original returns safe 503. Same-device duplicate
session uses SESSION_CONFLICT after commercial rollback and returns 409 only
after registry commit. Schemas 0/1 cannot persist conflicts and return 503;
schemas 2/3 retain legacy global unique restriction (cross-device session
collision returns prior 400), schema 4 allows independent sessions. No schema
change. Invalid new payloads retain 400 before session lookup. E6.4 will verify
concurrency, fault injection and the legacy HTTP behavior explicitly. No PROD changes.

## E6.4 — concurrency, failure and schema compatibility tests

E6.3 DEV accepted: 300 passed in 38.71s, four targeted in 2.28s, Ruff/ty clean.
Added three synchronized two-request concurrency cases, three injected registry
failure/retry cases (registry insert, history insert, deferred FK commit), and
five real HTTP schema compatibility cases (0–4). Checks include sale count,
revenue, stock, accepted event count, conflict identity/history and rollback.
Only disposable test databases and test code changed; no runtime or migration
changes. Expected full regression: 311 cases. Acceptance pending DEV execution.
