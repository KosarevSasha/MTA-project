# E9-F05 — import formatting

2026-12-08. OPEN; corrective iteration 1/3 authorized by chief engineer.
INT-036 run 48047683372 FAILED solely Ruff I001 in tests/test_inventory_service.py
and tests/test_startup.py. Diagnosis run 48049171373, job 147418098398,
INT036_DIAG_COMPLETE. All four environments: 812/812 pytest, ty and wheel PASS;
3248/3248 functional executions, 12/16 checks. Apply exact Ruff suggested multiline
import formatting only in both files. No runtime, SQL, test semantics, or criteria
changes. INT-037 full L4 RELEASE, parent INT-036, expected 812 per environment.
Closure requires successful regression, independent evidence verification and acceptance.
E9-F04 remains open; schemas 9/10 blocked for HTTP; no PROD authorization.
