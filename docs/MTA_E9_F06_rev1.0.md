# E9-F06 — CS-01 static type diagnostics

2026-12-08. OPEN; corrective iteration 1/3 authorized.
INT-038 run 48052971350 FAILED solely ty in four environments. Diagnosis run
48053832927, job 147434089181, INT038_DIAG_COMPLETE. 3468/3468 pytest,
Ruff and wheel PASS; 12/16 checks. ty reported unresolved-attribute at
 tests/test_stock_correction_service.py:236 and deprecated contextmanager
Iterator annotation at stock_correction.py:167. Change annotation to Generator
and explicitly assert record is not None before accessing applied_at.
No transaction or SQL changes; no weakened assertions or acceptance criteria.
INT-039 L4 RELEASE, parent INT-038, 867 tests per environment.
Closure requires regression, independent evidence verification and acceptance.
No schema admission or PROD authorization.
