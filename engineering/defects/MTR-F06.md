# MTR-F06 — TEST / regression fixture mismatch
Discovered during FINAL-05.5 first iteration. Candidate ae8bf50cff2ad84ed6d8453ba72acbe5542c1bba, self-test run 47807450695: Linux 148/149, Windows 148/149, test_results.ResultTests.test_not_run failed on each OS (ERROR != NOT_RUN). Both new violation preservation tests passed. History audit 47807450907 PASSED.

Cause: legacy fixture asserted NOT_RUN using only a status label and empty steps, without the explicit reason emitted by the actual TestExecutor. FINAL-05.5 validator requires deadline exhausted plus no recorded steps. This is a conservative test-contract change consistent with approved MTR-43, not evidence that a real server check regressed.

Approved correction: keep production validator and acceptance criteria unchanged; positive fixture uses actual executor record and removes stale setup-generated logs/XML; add negative test for absent reason, retaining original input, and negative test for contradictory recorded execution even with deadline reason. Both must produce ERROR and explicit diagnostic. Correction iteration 1 of 3; expected 151 tests per OS. Pending results of cross-platform rerun. No historical test reports altered; no server or PROD changes.

Scope note: this resolves the observed fixture mismatch, not all possible evidence contradictions or remaining FINAL-05.5 partial pytest evidence and violation enumeration tasks. 
