# MTR-F02 — REG / DEF
DEV-08.6 self-tests run 47781360676: 109 tests, 10 errors. ResultValidator reused `outcomes` (outer dict) as iteration list, causing TypeError on result assignment. Candidate fix separates `iteration_outcomes` from overall check outcomes. No criteria changed. Pending full self-test rerun and live profile calibration.
