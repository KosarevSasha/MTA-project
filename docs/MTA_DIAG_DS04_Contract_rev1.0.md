# DS-04 Engineering Monitor rev 1.0
GET /monitor/engineering, linked from existing commercial Monitor.
Existing operator session, redirect unauthenticated to /login; no new roles.
External same-origin JS/CSS, CSP, no-store, textContent only for dynamic data.
Default device MTA-001, editable device ID; observed boot selector with older
pages, explicit historical boot or latest first observed (not active proof).
Auto-refresh 5 s, pause/manual refresh, one request chain at a time; generation
guard prevents stale selection updates; failed diagnostic request clears values.
Sections SYSTEM/STATE, INPUT, GPIO, commanded OUTPUT, PAYMENT, UART, FIFO/STOCK,
NVS, NETWORK and DIAGNOSTICS. Missing values distinct from zero/false. Local
stock separate from existing commercial API inventory; commercial failure
does not invalidate diagnostic data. Receipt freshness not connectivity or
measurement freshness. Terminal ACK not bank confirmation.
Journal defaults to last 100 sequence numbers, source/level filters, manual
after_seq and next page bounded by through_seq. Copy visible page in Serial-style
text; JSON link exports the same filter and sequence range (up to 100 events),
not a frozen copy of the displayed page. Delayed arrivals can change it.
Exact integer handling for browser 64-bit sequences; no write/control actions.
No new dependencies, DB schema, ingestion or reader wire changes.
Browser behavior, real server integration and regression require tests.
No deployment or hardware changes. Existing static template directory is
public as in prior architecture; templates contain no secrets or data, API auth
is mandatory. Initial 5 s cadence and 100 record page are provisional.
