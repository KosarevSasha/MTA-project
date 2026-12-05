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

## E4.4 integration

The existing INSERT ON CONFLICT and subsequent comparison run inside the same
SQLite transaction. Only identical repeats receive already_accepted; conflicts
and uncomparable rows receive temporary generic HTTP 503 with no ACK until E5.
No stored payload is disclosed. Raw JSON is checked before any DB write (FastAPI
may already have parsed it); duplicate keys and nonfinite/overflow/rounding-prone
floats are rejected. Fractional JSON numbers must round-trip via Python float's
shortest decimal representation. v1 calendar strings must have explicit timezone
and seconds; nonzero submicrosecond digits are refused. Numeric timestamps are
refused. These stricter input rules require firmware compatibility review. Old
stored float values may already have lost precision before E4; this cannot be
recovered. Historical timestamps outside supported format are uncomparable.

## E4.5 follow-up audit

The transaction path retains INSERT ON CONFLICT as the serialization point;
comparison precedes all repeat commercial effects. Historical JSON comparison
now also checks decimal round-trip precision, refusing ambiguous stored numbers.
Added tests for changed sale price, concurrent conflicting LOAD, cross-device
Event ID reuse and uncomparable historical data. Existing v1 model ignores
unknown top-level keys; canonical comparison covers defined contract fields and
all data keys, not arbitrary ignored envelope extensions. Review this behavior
against the original API specifications before release. SHA-256 helper is
available for E5; no fingerprint persistence or cross-version equivalence is
implemented yet. Legacy rounding already persisted cannot be reversed. E4.5
requires repeat regression and static checks; no PROD authorization.
