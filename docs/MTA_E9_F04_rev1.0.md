# E9-F04 — suspected stock_corrections rowid replacement bypass

2026-12-08. Registered by approved SC67. OPEN, reproduction pending on complete schema 9.
The table has a TEXT primary key and implicit rowid. BEFORE INSERT guard
checks correction_id only. SQLite REPLACE can delete conflicting rowid
without DELETE trigger execution when recursive_triggers is OFF.
Test explicit rowid aliases with fresh valid correction_id on disposable
fully migrated database; compare original row and history count. Also audit
other unique-key replacement paths in referenced parents. No accepted
migration changes until separate chief engineer approval.
