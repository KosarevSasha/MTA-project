# E9-F04 correction — migration 010, rev 1.0

2026-12-08. Chief engineer approved SC68–SC73 and separate migration 010.
010_stock_corrections_hardening rebuilds only stock_corrections WITHOUT ROWID.
Preserve all fourteen fields, constraints, indexes and triggers, including
referencing conflict triggers. Migration 001–009 byte identities unchanged.
Copy all columns, verify historical snapshots, foreign keys, integrity, ledger,
schema and semantic validation before commit. Existing 009 remains inspectable.
Schema 9 and 10 startup remain blocked; Correction Service not implemented.
HTTP MTR matrix remains 6/8. Final target matrix adjustment requires separate
approval. No PROD authorization. Acceptance pending testing.
