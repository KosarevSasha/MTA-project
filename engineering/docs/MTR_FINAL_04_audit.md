# FINAL-04 — architectural audit, preliminary acceptance review
Status: NOT ACCEPTED. Candidate execution SHA 6e2b3c056b80955118095ab0ecf94784aec001ec; target 86ad29a15727ea1645f2f82bde49749d930c7a4b (engineering/ci-pilot). INT-016 run 47792443866 pending at audit time, plan artifact 16047612007.
Sources: approved MTR_Architecture_v1.0_MVP.md, DEV-08.8 draft, current runner code, archived INT-012, FINAL-01.1 and INT-015, FINAL-03 archive and cross-platform tests, GitHub branch metadata.
P = supporting implementation/operational evidence, not exhaustive compliance; R = unresolved technical/governance verification gap; G = human governance rule. Counts {"P":45,"R":7,"G":8}; no unconditional acceptance on these counts.
| Rule | State | Evidence or gap |
|---|---|---|
| MTR-01 | P | separate runner/target SHA and checkout |
| MTR-02 | P | registration history tests |
| MTR-03 | P | full SHA in plan |
| MTR-04 | P | JSON request separate from runner |
| MTR-05 | P | fixed command and selection catalog |
| MTR-06 | R | Disposable GitHub jobs and private environment verified; process-tree termination not demonstrated; trusted code only, not a sandbox. |
| MTR-07 | P | trusted pytest fixtures and wheel disposable DB |
| MTR-08 | P | machine JSON separate from conclusions |
| MTR-09 | P | INT-003 vs INT-005 |
| MTR-10 | P | INT-006 parent |
| MTR-11 | P | Exclusive archive and INT-013 live recovery rejection 47788456145; history retained, subject to governance MTR-17/54. |
| MTR-12 | P | read-only workflow, no deploy operation |
| MTR-13 | G | no automatic acceptance |
| MTR-14 | G | Chief engineer acceptance pending; no automatic authorization. |
| MTR-15 | P | engineering/test-runner |
| MTR-16 | P | individual JSON |
| MTR-17 | R | Registration refuses edits; GitHub branch API protected=false, protection.enabled=false. Additional rulesets unverified. |
| MTR-18 | P | INT-012 |
| MTR-19 | P | INT-006 |
| MTR-20 | P | runner_commit |
| MTR-21 | P | target_commit |
| MTR-22 | P | Path filters exclude docs; archive/docs commit 73722788 no workflows. |
| MTR-23 | P | Archive commit 73722788 triggered no workflows. |
| MTR-24 | P | INT-007 |
| MTR-25 | P | four separate runner jobs |
| MTR-26 | P | L1–L4 exercised |
| MTR-27 | G | risk-based selection by engineer |
| MTR-28 | G | bounded correction policy |
| MTR-29 | G | approval required |
| MTR-30 | G | 3 correction iterations / 2 infra retries, manual tracking; no automated enforcement. |
| MTR-31 | G | escalation required |
| MTR-32 | P | MTR-F01–F04 records, classification and history retained; F04 cause unconfirmed. |
| MTR-33 | P | INT-014 failed retained, INT-015 linked retry, archive indexes retain failures. |
| MTR-34 | P | INT-006 and INT-012 L4 passed; final INT-016 running; acceptance requires final result. |
| MTR-35 | G | criteria unchanged on retries |
| MTR-36 | P | request/plan/result/report |
| MTR-37 | P | version 1 fields |
| MTR-38 | P | fixed catalog |
| MTR-39 | P | planner |
| MTR-40 | P | unique logical job ID |
| MTR-41 | R | Archived reports contain actual OS family/Python/uv/SQLite; OS build and Ruff/ty/pytest version and full setup evidence verification incomplete. |
| MTR-42 | P | EXACT/MINIMUM; MANIFEST future by design |
| MTR-43 | R | Executor emits NOT_RUN; cancelled INT-015 J02 preserves unconfirmed_checks, not explicit per-check NOT_RUN; partial interrupted evidence not complete. |
| MTR-44 | P | missing evidence tests |
| MTR-45 | R | INT-015 recovery and FINAL-01.1 preserve known outcomes; metadata outage and incomplete interrupted evidence remain bounded; no proof of all violations. |
| MTR-46 | P | automatic reporter |
| MTR-47 | R | Worker ZIP IDs/digests, plan and report archive IDs/digests verified; complete per-artifact links and setup/wheel evidence coverage incomplete. |
| MTR-48 | P | UTC and durations in worker |
| MTR-49 | P | separate directories |
| MTR-50 | P | contents read; credentials not persisted |
| MTR-51 | P | no operational secrets passed; trusted code only |
| MTR-52 | P | Exact target allowlist in workflow_cli; governance of runner branch remains separate. |
| MTR-53 | P | single new file registration |
| MTR-54 | R | Same as MTR-17; registration enforcement is not repository immutability. |
| MTR-55 | P | Archived INT-015 recovery aggregates both original jobs; INT-012 full matrix. Requires saved plan and available metadata; missing mandatory evidence cannot pass. |
| MTR-56 | P | S1 transient GitHub artifacts, S2 16 original JSON in Git, S3 docs/defects. Important raw evidence not yet permanently archived. |
| MTR-57 | P | Archive indexes 001/002, 16 original JSON blob identities verified at 73722788. |
| MTR-58 | P | Engineering docs and archived reports in Git; final acceptance document pending. |
| MTR-59 | P | 123 own tests each Linux and Windows, run 47791263166. |
| MTR-60 | P | Cross-platform own tests and earlier L4; latest final regression INT-016 pending before use. |
## Defect disposition
CI-F01/F02 corrected in pilot; transfer to server working branch and verification separate. MTR-F01 verified INT-006 and INT-012; F02 corrected and verified 109 self-tests and INT-009–011, later 123 per OS; F03 verified archived FINAL-01.1 (J02 ERROR ambiguous, J03 ERROR internal timeout) and INT-015 cancellation recovery. F04 original validation cause unknown; retry successful, normal workflow restored exact blob, retain defect as mitigated, not root-cause closed.
## Before acceptance
- INT-016 final L4 and exact-byte archive pending.
- Resolve or explicitly disposition R rules; no weakening of zero-error acceptance. Branch protection disabled per branch API; rulesets endpoint unavailable; no settings changed. Engineer must approve governance policy. Recovery cancellation attestation is an operator declaration, not independently established GitHub cause. Re-running recovery workflow can produce separate artifacts; exclusive archive identity is required.
- Preserve important primary evidence before expiry; 16 terminal JSON are permanent, raw logs are not. Own tests run default Python versions 3.14.4 Linux/3.12.10 Windows; server execution pinned 3.14.10.
- Candidate operating boundary: trusted code, disposable runners, no PROD, no operational secrets, read-only executor. Process-tree termination not guaranteed by subprocess timeout. Missing preflight plan cannot be recovered.
- Chief engineer decision required; no deployment or server branch changes.
