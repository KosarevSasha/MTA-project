# DIAG-F13 — SQLite sidecar separation
OPEN pending DIAG-INT-01 correction 1. Pilot 48492358937 FAILED 32/40,
3992/3992 full regression, 483 s. All four OS/schema positions failed
INT01-03 and INT01-04 with Unsafe path accepted. Constructor-only probes;
no commercial file damaged. Audit 48492358884 PASSED 13 s.
Change DiagnosticStore._check_separation to compare main + diagnostic
-wal/-shm/-journal against operational main + -wal/-shm/-journal/
.maintenance.lock, resolved paths and samefile. Fail closed on unexpected
filesystem errors. Existing checks before provision/read/write retained.
Add symmetric path and hardlink cases, late alias and symlink tests,
positive separation. Windows symlink privilege absence is explicit skip,
not a pass. Trusted local DEV/TEST configuration only; not a defense
against concurrent hostile filesystem mutation (TOCTOU). No commercial
schema/API change, no deployment. Repeat full four-position matrix.
