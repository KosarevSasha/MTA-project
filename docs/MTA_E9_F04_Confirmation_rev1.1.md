# E9-F04 — confirmation and candidate fix, rev 1.1

2026-12-08. CONFIRMED, OPEN. Full SQL resource reproduction on disposable
in-memory database, SQLite 3.46.1. Probe commit 79ad093a28a94a63967c7840c47c14ce740b9fca,
run 48046433713, job 147408684793, history audit 48046433569 PASSED.
All three explicit rowid aliases (rowid, _rowid_, oid) replace original
stock_corrections row with a different valid correction_id when
recursive_triggers=OFF. With ON all three rejected. Final marker
E9_F04_PROBE_COMPLETE. Probe checks actual SQL resources, not full migration
manager/ledger. event_conflicts index_list confirms conflict_hash index nonunique.
Proposed WITHOUT ROWID eliminates the hidden row identity in correction table;
simplified local SQLite experiment rejects all aliases and same-PK REPLACE
in both recursive trigger modes. Not yet tested against complete candidate.
Do not rely solely on connection PRAGMA recursive_triggers.
Preserve existing correction history, schema fingerprints and migration ledger.
No in-place rewrite of applied migration 009 authorized. Prefer separately
versioned migration if existing 009 databases must remain upgradeable; exact
migration policy and MTR extension require chief engineer decision.
No source/SQL changes, no PROD, no schema admission.
