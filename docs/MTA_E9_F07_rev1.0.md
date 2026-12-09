# E9-F07 — CLI import ordering

2026-12-09. OPEN; corrective iteration 1/3 authorized by chief engineer.
INT-040 run 48251861339 attempt 1, target f647cfaf6a8efd7546b98b1da6d06703262584b8, FAILED.
Original report SHA256 d12ab0a4392a7064d0a6aa6fae0e08eb28ca98ce41fa4f150b99897b6f4425c2.
Ruff I001 in test_cli_integration.py and test_cli_native_identity.py on all four jobs. Apply exact import ordering suggested in logs.
INT-041 L4 RELEASE, parent INT-040; 932 tests per environment; zero failures/errors/skips. Closure requires verified regression and engineering acceptance. No PROD or HTTP schema admission.
