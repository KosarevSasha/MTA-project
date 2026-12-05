# A09 — Operational maintenance lock

Server and public migration apply functions use an exclusive OS lock on
`<resolved database path>.maintenance.lock`. The server holds it for its
lifespan; apply holds it across the entire migration sequence. A server unable
to acquire it starts with operational API disabled (503); restart after
maintenance. Lock acquisition failure must not create a backup or modify the DB.

Windows uses msvcrt byte-range locking, Linux uses flock. The persistent
sidecar is not a stale lock: the OS releases ownership on descriptor close or
process exit. Never delete or replace the sidecar while any participant runs.
The directory must be writable by the service account and maintenance must
use the same account/path. One server process per operational DB is supported.

This is cooperative locking, not protection against arbitrary SQLite writers,
old server builds, hard-link aliases, or manual file replacement. Stop all
writers and verify the configured path before maintenance; use local filesystems.
Do not run migrations against production until deployment permissions and Linux
behavior are verified. Read-only inspection is not locked. The CLI preliminary
inspection may race, but the selected apply revalidates under the exclusive lock
and refuses an incompatible state.

## Post-commit cleanup failure (F02)

If a migration transaction commits but restoring the connection's foreign-key
mode fails, stop the sequence, close the connection and report overall FAILED
with the committed step marked COMMIT. Do not assume rollback. Inspect the
actual schema version before retrying with a new backup path. F01 validates
sequence metadata and current maximum IDs for sales and device_errors on
inspection and before apply; future AUTOINCREMENT tables must extend that
mapping. Deleted historical maxima cannot be recovered from current rows alone.
