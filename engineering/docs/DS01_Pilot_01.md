# DS-01 targeted pilot 01
2026-12-09. Exact target ae6c7da81a79cc6f2cafb7953fcaddd81e1ea90c. Two hosted OS jobs,
Python 3.14.10, uv 0.13.13. Run 14 existing storage tests with exact count,
no skips/failures/errors, Ruff and ty on the two added files. Record original
JUnit, logs, report, manifest. Separate targeted smoke, not MTR L4, does not
change MTR core or acceptance criteria. No production, hardware, secrets,
or deployment. Full regression and additional capacity/concurrency cases
remain pending. No new Windows authorization pilots.
