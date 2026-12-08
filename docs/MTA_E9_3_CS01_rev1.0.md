# CS-01 implementation audit and initial tests

2026-12-08. SC60–SC66 implemented; SC67 closed through migration 010.
Schema-10 only; no CLI, HTTP or PROD adapter. Authorizer callback is trusted
boundary, not OS authentication. DEV/TEST path binding must be established
by E9.4. Schema/ledger checked inside transaction after BEGIN, rather than
before lock, to avoid a schema check/use race. Read paths use mode=ro.
PREVIEW status preview, history found/correction_not_found; apply uses SC21.
Identifiers use existing API format, UUID canonical lowercase; notes preserve
exact UTF-8 including empty/whitespace, reject NUL and non-text. Audit
simplified notes validation to avoid accepting non-text via equality.
Revision overflow maps storage_error. Identity check after commit can report
storage_error even when committed: retry identical ID/parameters.
Initial tests cover contract, CAS, replay, references, auth seam, old schemas,
rollback and commit denial, clock, compensation and table isolation.
Concurrency against actual commercial Event Service and uncertain-commit
replay still require dedicated E9.6 campaign; current replay uses Inventory
Service delta, not full SALE event. No real OS authorization, no production
readiness claim. No migration or accepted service changes.
