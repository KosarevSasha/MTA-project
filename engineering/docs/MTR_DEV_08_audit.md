# MTR-DEV-08 — complex verification, iteration 1
Baseline MTR-INT-006 run 47772151747, target 86ad29a15727ea1645f2f82bde49749d930c7a4b, runner bb89b5143a0efdb15712b01feb4ffa7b6cf8a16d. Original report downloaded and independently parsed; JSON SHA-256 df4a977c4df4c52b9e04902ba06f8bcfa9c523359c16bbcaadc77fe8c1fb7ff2, four jobs PASSED, 605 each, zero errors/failures/skips. CI-F02 and MTR-F01 corrections verified on L4; server branch transfer not performed.
## Remaining acceptance gates
- preflight REJECTED/ERROR machine evidence, no matrix (iteration 1).
- authoritative cancellation/timeout and incomplete-job handling; current missing results fail closed but cancellation not fully distinguished.
- corrupt/missing archive and independent validation disagreement tests (iteration 1).
- permanent exact-byte report archive in Git by separate authorized actor, no workflow write token.
- QUICK/CONCURRENCY/MIGRATION still unsupported; no silent substitution.
- actual environment metadata and full setup evidence verification; test runner own cross-platform tests, final regression after modifications.
- registration history protection and explicit trust policy; no force pushes.
- acceptance is chief engineer decision. No PROD access.
