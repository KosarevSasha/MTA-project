# DIAG-F01–F09 closure — 2026-12-10
Scope: targeted diagnostic pilots, not DIAG-01.3 acceptance.
F01/F02 CLOSED: run 48273227323 28/28, 43 s.
F03/F04/F05 CLOSED: run 48279282018 74/74, 44 s.
F06 CLOSED: run 48283375319 116/116, 41 s (job reports reviewed).
F07 CLOSED scoped to nonrecurrence: original run 48284681928 timeout 205 s;
test ASGI lifecycle corrected; exact original hanging test not established.
Correction 1 48285906456 49 s no timeout; correction 2 48286635343 39 s.
F08 CLOSED: correction 1 Windows XML identifies two static resource failures,
CRLF vs text normalization; byte comparison correction 2 132/132.
F09 CLOSED scoped to synthetic failure-output probe: run 48487637333 PASSED
2026-12-10 06:28:33–06:28:50 UTC, 17 s; audit 48487637094 PASSED 10 s.
Actual pilot executed with simulated subprocess outputs, invalid byte, Cyrillic,
special character and failed pytest; failed status/code preserved; subsequent
static command invocations verified. No actual Ruff/ty execution in this probe.
Local ZIP integrity and manifests independently rechecked 2026-12-10:
DS01 correction 1 both (5 files each), DS02 correction 1 both (5 each),
DS04 correction 1 Windows (7), correction 2 both (7 each); SHA256 agrees with
Actions metadata, JUnit inspected. DS03 correction 1 original ZIP not locally
rechecked in this review; machine logs support targeted closure.
Permanent original ZIP archival still pending. No claim full system acceptance.
Separate unresolved risk: diagnostic sidecar path may overlap operational
main/sidecar. Must test and correct before DIAG-01.3 acceptance. Firmware wire
enum/field matching, browser behavior, full regression, concurrency, capacity,
real hardware and deployment remain separate.
