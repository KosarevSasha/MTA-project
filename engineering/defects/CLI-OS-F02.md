# CLI-OS-F02 — transaction timing instrument

2026-12-09. OPEN; correction 2 authorized. Linux pilot run 48257836486,
artifact 16261437594, ZIP SHA256 21659253ff1e8c0defd28017002d7e7de2956c8a342dd8ce7859b4741800cfa3.
Previous functional evidence: 19/19 CLI subcases PASSED, timing field null,
whole pilot FAILED. Suspected cause: original instrumentation traced all
sqlite3 connections including reference schema reconstruction; not yet
proven by original trace because that trace was not persisted.
Corrective action: instrument exact target URI only; capture connection
identities, statement verbs, BEGIN entry/return and context exit entry/return.
Require one target connection, one BEGIN/COMMIT, no rollback, ordered
boundaries, applied status and persisted inventory/history. Report lower and
upper bounds on transaction lock duration, not exact internal timestamps.
Same 19 functional subcases and timing success gate. No server changes.
No relaxed acceptance; closure pending new run and independent verification.
