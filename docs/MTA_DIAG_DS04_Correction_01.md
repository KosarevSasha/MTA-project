# DS-04 correction 01 — DIAG-F07
2026-12-09. Original run 48284681928 failed on both OS due to pytest
TimeoutExpired at 180 seconds; total elapsed 205 s (10:47:05–10:50:30 UTC).
No completed JUnit count or static analysis verdict; no inferred pass count.
Original archives 16273047933 (Linux), 16272913178 (Windows) retained.
Audit 48284681725 passed. Original target 6108699f13e022cc1ad266d91c2bf38279c25edd.
DIAG-F07 OPEN: suspected invalid ASGI test receive lifecycle, repeatedly
returning completed http.request instead of waiting for disconnect.
Correction sends request once, waits asynchronously until final response
body, then returns disconnect; per-exchange 10 s guard. No server runtime
changes or assertions removed. Hypothesis requires verification by repeat
pilot; original exact hanging test not established because captured output
was lost on TimeoutExpired. Runner correction separately retains partial
output, per-test verbose progress and runs remaining static checks even
after a failed test command. Keep 180 s pytest limit. Formal closure
requires evidence review. No deployment.
