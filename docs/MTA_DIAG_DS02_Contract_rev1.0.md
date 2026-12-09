# DS-02 diagnostic API increment
POST /api/v1/diagnostics, UTF-8 JSON, 32768 bytes, no compression, <=16 events.
Explicit MTA_DIAG_ENVIRONMENT=DEV or TEST and absolute MTA_DIAG_DB_PATH enable
isolated storage at startup; otherwise 503. Existing device key auth, no
operator login for ingestion. No production authorization. Environment is
a trusted configuration label, not a security boundary or proof of isolation.
Envelope protocol_version=1, device_id, firmware_version, canonical UUIDv4
boot_id, dropped_events, snapshot (nullable), events; optional reset_reason.
At least one snapshot or event. Snapshot requires uptime_ms and state.
The exact initial allowlist is services/diagnostic_protocol.py. Unknown fields
and codes fail closed; no raw payload/free-text logs. Extend code catalog
alongside firmware as required. Occurrence time normalized UTC or null.
HTTP 200 after commit with device_id, boot_id, accepted_sequences (including
identical repeats), snapshot_status=stored/duplicate/stale/absent, inserted,
duplicates. A stale snapshot is not a new observation. Firmware must match
device/boot and exact acknowledged sequences before freeing queued records.
400 malformed/invalid, 401 bad key, 409 divergent identity, 413 too large,
415 unsupported media/encoding, 503 disabled/storage/auth config unavailable.
No raw input or secrets in error messages. Independent router; no operational
API or schema changes. Configuration failure leaves commercial API unchanged.
Initial source implementation, tests and actual runtime verification pending.
No deployment, ESP update or production operations. DS-03 reads/export later.
