# E8 — Event time semantics, rev 1.0

2026-12-06. TM1–TM30 approved in working discussion. Baseline E7: 464 tests.
E8.2.1–2: schema 7 rebuilds events, sales, device_errors; adds inventory.updated_at.
Historical created_at copied exactly into device_time; received_at and updated_at NULL.
Fault status derived from clear_event_id. Existing columns preserved by Integrity Manager;
new backfill verified before ledger commit. Both AUTOINCREMENT high-water marks retained.
All E7 triggers restored; reference schema independently replayed without data copy.
Server startup deliberately refuses schema 7 until service adaptation. No PROD changes.
Pending: full MT01–MT22 tests; strict calendar validation, receipt insertion requirements,
chronology across differing timestamp formats, monitor and fault service adaptation.
Interim SQL fault chronology retains original lexical rule to preserve legacy data;
semantic chronology is not yet implemented. Schema 7 is not production-ready.

E8.2.3 initial test package: pin legacy service fixtures to schema 6, test full
packaged migration through 7, startup refusal, historical data and counters,
unknown sale/fault times, E7 guards and injected backfill failure rollback.
Additional MT coverage and audit remain pending. No runtime service changes.
