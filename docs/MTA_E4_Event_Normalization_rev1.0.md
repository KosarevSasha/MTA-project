# E4 — event normalization, DEV design rev 1.0

DB1/DB4 implementation starts with API v1. Canonical representation includes
api_version=1, event_id, device_id, event_type, session_id, created_at (UTC),
data (all keys, nested objects and arrays). Object order and whitespace are
irrelevant; types and array order are significant. IDs and strings are not
trimmed or case-folded. Null and omitted data keys differ. Missing session_id
and explicit null are equivalent under the existing v1 model.

Canonical JSON uses Python json deterministic serialization, ASCII escapes,
sorted keys and no non-finite numbers. SHA-256 is a fingerprint, not the sole
criterion of equality. Historical data is not rewritten. Stored ambiguous JSON
or timezone-less timestamps are UNCOMPARABLE, never acknowledged as identical.

E4.1–E4.3 provide pure comparison primitives. E4.4 must validate raw request
JSON before lossy parsing (duplicate keys, non-finite numbers); parsed float
and datetime precision limits need explicit treatment before integration.
The existing v1 schema has no API-version column; only v1 is supported here.
Cross-version comparison and P5.2 fields require the original API v2 spec.
E4.4 must use the existing atomic insert/conflict transaction, return 503
without ACK for conflicts/uncomparable until durable conflict logging E5.
409 only after conflict persistence as required by DB4. No schema or PROD changes.
