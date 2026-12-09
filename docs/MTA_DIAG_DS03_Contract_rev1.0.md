# DS-03 reader contract rev 1.0
Read-only routes under /api/v1/diagnostics:
GET /{device_id}/boots (limit 1..500 default 100, offset)
GET /{device_id}/snapshot (?boot_id optional)
GET /{device_id}/boots/{boot_id}/events
GET /{device_id}/boots/{boot_id}/export (JSON attachment)
Events/export: after_seq exclusive, through_seq inclusive optional upper bound,
limit 1..500, source and level exact allowlist filters. Response contains
has_more, next_after_seq, through_seq and coverage. Pass through_seq and cursor
for subsequent pages; this bounds the sequence range, not a frozen database
snapshot across requests. Late arrivals below cursor can be missed; rerun
range for final analysis. Each individual export is one SQLite read transaction.
No claim of a complete export when has_more is true. No cross-boot sequence ordering.
Boots ordered by first server receipt, not last packet; default snapshot selects
latest first-observed boot, never claims actual active boot. Unknown older boot
arriving for first time later can still rank first. Explicit boot selector.
Snapshot receipt age 10 s provisional threshold; receipt freshness is not proof
of measurement freshness or connectivity. Missing snapshot remains null.
Coverage missing_through_last = max(seq)-count, includes initial holes, may
shrink when delayed packets arrive. Not identical to firmware dropped counter;
unknown tail and reboot RAM losses cannot be inferred. No synthetic events.
Operator cookie required; device key does not grant reading. GET only,
no-store on successful responses, no arbitrary SQL or path selection.
DiagnosticStore mode=ro/query_only, checked identity/schema, one read transaction,
short timeout; no changes to operational DB, schema or ingestion contract.
No deployment. Tests and integration pending.
