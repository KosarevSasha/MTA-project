# DIAG-F14 — Windows integration fixture handle lifetime
OPEN pending correction 2. Correction 1 Windows 6/8 both completed 10/10
functional assertions, 1021 pytest passed and static checks passed, but
temporary directory cleanup failed WinError 32 on commercial.db.
Source review identifies module-level conn bound by with sqlite3.connect(op)
as conn; sqlite3 connection context commits/rolls back but does not close.
Other direct SQLite contexts in fixture share this lifetime flaw.
Migration _connect already uses closing. Correction adds closing to all five
direct SQLite contexts, preserves explicit transaction scope for seed and
lock, closes HTTPError response. Final machine outcome PASSED only after
TemporaryDirectory exits successfully and root no longer exists.
No ignore_cleanup_errors, GC workaround, retry or waiver. Original checks
unchanged. Repeat four jobs full regression plus Ruff/ty; same runtime target.
Root cause hypothesis verified only by repeat. Capacity/restart and permanent
evidence archive still pending. No runtime edits or deployment.
