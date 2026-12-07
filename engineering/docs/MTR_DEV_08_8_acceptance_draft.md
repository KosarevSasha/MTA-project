# MTR v1.0 MVP — draft acceptance dossier (DEV-08.8)
Status: DRAFT / NOT ACCEPTED. Chief engineer decision required under MTR-14. No PROD permission.
Candidate runner: 4ceab569fd57508e80dbe327fd279a76909da79b; target: 86ad29a15727ea1645f2f82bde49749d930c7a4b (pilot, not server working branch).
## Evidence
- Self-tests 109/109, run 47781522653, implementation 37facc06a98d9629766ae86bae758219d1edc737.
- INT-012 run 47783059621: four worker PASSED, reporter PASSED, EXACT 605 each (2420 executions), Ruff, ty, JUnit, wheel. Report artifact 16042952749, JSON SHA-256 52044e56f20c9d7046bad9e11e3019b8a12d2221861f63cdd3d7356302b41c38. Evidence here is log-based, not a fresh independent JSON extraction.
- INT-009 QUICK run 47781604520, INT-010 CONCURRENCY run 47781612169 (5 x 3), INT-011 MIGRATION run 47781618366: PASSED.
- INT-003 negative EXACT, INT-007 REJECTED, INT-005 ERROR, INT-006 successful recovery, INT-008 live metadata reconciliation.
- Archive batch 001: e2f97cd8038db317d22a4ba66a690e29d3eeb1de; later reports still need archival.
## Rule-by-rule preliminary audit
P = evidence of implementation/operation, not exhaustive proof; R = remaining verification or implementation; G = governance requirement, not a software test.
| Rule | State | Evidence or gap |
|---|---|---|
| MTR-01 | P | separate runner/target SHA and checkout |
| MTR-02 | P | registration history tests |
| MTR-03 | P | full SHA in plan |
| MTR-04 | P | JSON request separate from runner |
| MTR-05 | P | fixed command and selection catalog |
| MTR-06 | R | disposable environments; process-tree isolation not proven |
| MTR-07 | P | trusted pytest fixtures and wheel disposable DB |
| MTR-08 | P | machine JSON separate from conclusions |
| MTR-09 | P | INT-003 vs INT-005 |
| MTR-10 | P | INT-006 parent |
| MTR-11 | P | archive exclusive creation; history retained |
| MTR-12 | P | read-only workflow, no deploy operation |
| MTR-13 | G | no automatic acceptance |
| MTR-14 | G | chief engineer acceptance pending |
| MTR-15 | P | engineering/test-runner |
| MTR-16 | P | individual JSON |
| MTR-17 | R | registration rejects edits; branch protection not confirmed |
| MTR-18 | P | INT-012 |
| MTR-19 | P | INT-006 |
| MTR-20 | P | runner_commit |
| MTR-21 | P | target_commit |
| MTR-22 | P | path-filter design |
| MTR-23 | P | archive commit no run |
| MTR-24 | P | INT-007 |
| MTR-25 | P | four separate runner jobs |
| MTR-26 | P | L1–L4 exercised |
| MTR-27 | G | risk-based selection by engineer |
| MTR-28 | G | bounded correction policy |
| MTR-29 | G | approval required |
| MTR-30 | G | three correction iterations / two infra retries; manual tracking |
| MTR-31 | G | escalation required |
| MTR-32 | P | MTR-F01/F02 records |
| MTR-33 | P | original runs retained |
| MTR-34 | P | INT-012 L4 |
| MTR-35 | G | criteria unchanged on retries |
| MTR-36 | P | request/plan/result/report |
| MTR-37 | P | version 1 fields |
| MTR-38 | P | fixed catalog |
| MTR-39 | P | planner |
| MTR-40 | P | unique logical job ID |
| MTR-41 | R | actual versions recorded; OS build and full setup evidence coverage incomplete |
| MTR-42 | P | EXACT/MINIMUM; MANIFEST future by design |
| MTR-43 | R | NOT_RUN implemented; interrupted steps coverage incomplete |
| MTR-44 | P | missing evidence tests |
| MTR-45 | R | mixed outcomes tested; total cancellation and metadata outage recovery pending |
| MTR-46 | P | automatic reporter |
| MTR-47 | R | worker archive IDs and digests; complete artifact references pending |
| MTR-48 | P | UTC and durations in worker |
| MTR-49 | P | separate directories |
| MTR-50 | P | contents read; credentials not persisted |
| MTR-51 | P | no operational secrets passed; trusted code only |
| MTR-52 | P | explicit SHA allowlist |
| MTR-53 | P | single new file registration |
| MTR-54 | R | same as 17 |
| MTR-55 | R | all planned jobs in normal report; whole-run cancellation recovery pending |
| MTR-56 | P | separate storage layers |
| MTR-57 | P | batch 001 exact-byte archive |
| MTR-58 | P | docs in Git; final acceptance not yet issued |
| MTR-59 | P | 109 self-tests |
| MTR-60 | P | self-tests and INT-012 for candidate; Windows self-tests still pending |
## Blocking verification before unconditional acceptance
1. Actual hard timeout and whole-workflow cancellation; recovery of report when reporter cancelled; preserve existing artifacts. No claim these are proven by mocks.
2. Archive INT-009–012 original reports and check hashes; preserve important raw evidence before expiration.
3. Run own tests on Windows, verify actual environment metadata and setup evidence. Review branch protection and registration immutability.
4. Close or explicitly disposition remaining audit gaps; record final candidate SHA and chief engineer decision. No transfer of CI-F01/F02 into server working branch in this stage. No weakening criteria.
