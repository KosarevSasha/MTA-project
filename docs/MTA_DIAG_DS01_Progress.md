# DS-01 implementation increment
2026-12-09. DG01–DG05, SC108. New standalone DiagnosticStore, no integration
with application startup or HTTP yet. Explicit provision, existing-file-only
writes, schema marker and exact table definitions, operational path/alias
checks, independent transaction, exact event retry and divergent retry
rollback, latest snapshot per boot, monotonic drop count. No active boot
inference from last receipt. Main file budget 100,000,000 bytes; DELETE
journal selected to avoid WAL accumulation. Transient rollback journal and
disk headroom separate; not a proven aggregate hard disk quota.
Strict wire allowlists, UTC canonicalization, ACK status mapping, body cap,
authentication and configuration binding are DS-02. Storage accepts trusted
typed internal input, not untrusted HTTP directly. No remote management.
14 targeted tests added; not executed in this commit session. Full regression
and capacity/concurrency/failure tests pending. No changes to operational
storage, migrations, E9, ESP, FirstVDS or secrets. Implementation currently
on feature/v1.6-diag; isolated runtime schema 8 only for future bench use.
