# DS-01 targeted pilot correction 1
2026-12-09. Original run 48272338569 FAILED, 32 seconds. 28/28
functional executions passed, ty passed both platforms. DIAG-F01/F02
Ruff failures confirmed in original ZIPs, all manifest hashes verified.
Corrected target d77c33eaf2dc01bae51478b00cb091822924be30.
Repeat identical 14 tests per OS and Ruff/ty, same hosted matrix, same
locked environment, same pilot script and exact acceptance gate.
Original target and run preserved; no change to MTR core.
Report elapsed wall-clock time from GitHub run timestamps and pytest
duration from original logs. Final acceptance and additional concurrency,
capacity, and full regression remain separate.
