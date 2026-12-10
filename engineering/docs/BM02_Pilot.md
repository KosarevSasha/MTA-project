# BM-02 extended browser pilot
12 checks: exact >2^53 seq/uptime/counter and JSON; last 100 seq; first page;
bounded second page despite new arrival; severity filter; real clipboard;
pause; stale receipt; rapid boot switching; empty device; actual session
cookie removal; no uncaught JS errors. Same server SHA
07d616466d62174f4f60faa992458ac3e3435541, Ubuntu24.04, Python3.14.10,
Playwright1.51.0. Actual loopback API and SQLite, no operational DB.
Synthetic inputs only. Real hardware, operational inventory, concurrency,
sidecar separation, capacity, full regression remain separate. No runtime edits.
