# FINAL-05.7 preliminary findings — not acceptance
INT-026 normal L4 reporter PASSED, run 47869068611. Independent export pending.
Source review of report_manager.py and job_reconciliation.py identifies three boundary gaps to reproduce before closure:
1. A syntactically valid supplied check_results can contradict independently verified validation; aggregate may return PASSED while violations contain FAILED. MTR-43/44.
2. Duplicate artifact association marks job ERROR but leaves previously derived check results PASSED; evidence association is ambiguous. MTR-43/47.
3. Reconciliation terminal wrappers retain prior_records but aggregate violation extraction does not traverse them; verified case failures can be absent from violations after infrastructure failure. MTR-45.
These are candidate defects, not yet dynamically reproduced. No criteria changed. Do not mark final acceptance until disposition, regression and audit.