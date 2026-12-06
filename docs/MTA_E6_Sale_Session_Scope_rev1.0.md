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
