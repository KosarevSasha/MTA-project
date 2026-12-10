# BM-01 correction 1 — DIAG-F10
Run 48488495058 FAILED, 8/12 checks passed, BM01-09 failed, 3 not executed.
Elapsed 60 s, 06:34:47–06:35:47 UTC 2026-12-10. Audit 48488495017 PASSED 8 s.
Observed DISPENSING instead of SUCCESS within Playwright default assertion
timeout 5000 ms; application interval itself 5000 ms. Hypothesis: test
deadline coincides with first poll before HTTP completion. Not proven
application is defect-free. DIAG-F10 OPEN pending repeat.
Explicit 12 s bound for actual automatic successful snapshot response,
verify selected boot and payload SUCCESS, then assert DOM SUCCESS with
explicit 12 s bound. Record elapsed time to response. No manual refresh
inside automatic check. Wait for preceding manual request chain and journal.
Same 12 checks, same server SHA 07d616466d62174f4f60faa992458ac3e3435541,
same Ubuntu 24.04, Python 3.14.10 and Playwright 1.51.0. No application change.
Original artifact 16373292125 retained; independent ZIP verification pending.
No production or hardware. Extended browser and integration gates separate.
