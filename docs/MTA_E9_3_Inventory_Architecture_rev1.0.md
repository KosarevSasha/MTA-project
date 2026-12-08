# E9.3 Inventory Service — SC46–SC52

2026-12-08. Chief engineer approved SC46–SC52.
SC46: read_inventory, apply_delta, apply_absolute; common validation/write path.
SC47: InventoryState(device_id, product_id, quantity, revision, updated_at);
absent revision/time represented as None.
SC48: existing positions only; no automatic insert.
SC49: quantity/revision integer range 0..2^63-1; no overflow/reset.
SC50: one atomic UPDATE for all available stock fields, with expected
quantity and revision predicates on schema 9; RETURNING.
SC51: nonregressing_time(previous,current); revision independent of clock.
SC52: InventoryChange contains before/after; caller owns history and ACK.

## Writer audit
Reviewed all operational service modules and API routers: only events.py
apply_commercial_projection writes inventory quantities; monitor reads.
Heartbeat, conflict, fault, sequence, classifier and normalizer do not write.
Baseline SQL creates the table, migration 007 adds updated_at, 009 adds revision
and guards; backup script copies/validates rather than updates inventory.
tests/virtualmta.py cmd_seed uses INSERT OR IGNORE with quantity zero:
test-only initialization, not a stock mutation, leave separate. Schema 9
default revision zero. No new production registration mechanism.
Manual SQL/privileged access is outside the runtime service boundary.
No production CLI entry point apart from server in pyproject.toml.

## Implementation boundary
Preserve schema-7 internal projection compatibility for existing isolated tests
if required; normal server admission remains blocked for 7 and 9.
Inventory helper operates on caller cursor; caller must hold BEGIN IMMEDIATE
for mutation. Do not infer lock mode from sqlite3 in_transaction alone.
No modifications to accepted migration 009 or prior migrations.
Further exact error mapping and schema-9 service testing to be verified.
