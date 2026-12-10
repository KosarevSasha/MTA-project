# DIAG-INT-02 capacity and restart pilot
Same target abd1ecbdd4191208518ebd737cdbddc62545bf48; Linux/Windows x schema 6/8. Test-only entrypoint
injects DiagnosticStore limit 65536 through existing constructor, actual
uvicorn and real SQLite page ceiling, not production default 100 MB load test.
No monkeypatch of persistence, SQLite or HTTP response. Up to 512 batches
of 16 valid events until 503. Check unchanged all three diagnostic tables
after refusal, readable historical journal/snapshot, commercial sales,
restart at same full limit, explicit bench ceiling increase to 262144
on restart, exact rejected packet acceptance and idempotent retry,
integrity/stock and directory cleanup. No deletion, no production capacity
override, no abrupt-power-loss claim. 10 checks + cleanup per job.
Full regression already passed on unchanged target in INT01 C2; not repeated
in this focused pilot. Permanent archive and independent ZIP checks pending.
