# E9.3.5 — Correction Service contract rev 1.0

2026-12-08. Chief engineer approved SC60–SC67.
SC60: services/stock_correction.py exposes preview_correction, apply_correction,
get_correction, independent of CLI/HTTP.
SC61: immutable CorrectionRequest: correction_id (canonical UUID v4), device_id,
product_id, expected_quantity, expected_revision, new_quantity, reason_code,
reason, optional related_conflict_id, related_gap_id, notes. Trusted operator
identity separate; server computes applied_at and delta.
SC62: exact equality of all request fields and trusted operator_id; no text
normalization. Exclude derived applied_at, new_revision, delta from retry comparison.
SC63: authorize, validate format, bind target DB/schema, BEGIN IMMEDIATE,
lookup ID, check quantity/revision, no-op/references/range, capture UTC inside
transaction, INSERT history, apply_absolute, COMMIT then success. Rollback
on error before commit; uncertain commit outcome requires same-ID replay.
SC64: identical replay returns already_applied without mutation even after
subsequent sales; changed valid request under same ID returns correction_conflict.
SC65: applied/already_applied return original history, not current inventory.
Other statuses as SC21; use preview for current inventory.
SC66: priority authorization, format, DB/schema, ID, position, CAS, no-op,
references, revision overflow, storage/commit.
SC67: register E9-F04 suspected rowid replacement bypass of append-only
history; reproduce on complete schema 9; separate approval of SQL fix,
regression required. Accepted migration 009 not modified by this decision.
Exact production authorization/environment binding and CLI remain E9.4.
Schema 9 HTTP startup remains blocked. No PROD authorization.
