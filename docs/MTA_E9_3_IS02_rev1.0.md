# E9.3.4 — IS-02 integration

2026-12-08. Chief engineer approved SC53–SC59 and IS-T17–IS-T28.
SC53/54: Event Service delegates all commercial stock updates to apply_delta;
events/sales, validation, idempotency, transaction and ACK remain with caller.
SC55: existing BEGIN IMMEDIATE and storage context unchanged; errors rollback.
SC56: legacy missing/invalid stock or range rejection maps to original per-event
400 reason; revision exhaustion, unexpected CAS and other internal rejections
map to existing generic 503 storage response. SC57: idempotency precedes mutation.
SC58: revision overflow is a storage error, not an accepted event.
SC59: schema 9 startup remains blocked; isolated service tests only.
IS-T17–T28 implemented by direct service tests and existing HTTP regression.
New 20 cases (3 success/retry + 9 rejection + 3 overflow + 3 injected rollback
+ 1 clock/heartbeat + 1 delegation); expected 778 per environment, 3112 total.
No changes to Inventory Service, accepted migration 009, API contract, startup,
firmware or PROD. Full schema-9 HTTP matrix and COMMIT failure campaign later.
Acceptance pending MTR and engineering audit.
