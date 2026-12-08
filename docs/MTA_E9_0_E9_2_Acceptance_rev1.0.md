# MTA E9.0 and E9.2 acceptance — rev 1.0

2026-12-08. Chief engineer explicitly accepted E9.0 and E9.2 and authorized
recording closure of E9-F01/E9-F02 and proceeding to E9.3.
Acceptance scope: DEV/TEST storage migration and baseline regression only.
E9.0: target 3ce98e6958581e548748ac10b30c61ae253cc418, INT-028 run
47994220615, 605 x 4 = 2420 passed, 16 checks, archive 007
0be8c2b115628b38dee43dc9a1a03899d64af73e.
E9.2: SC31–SC38, final tested target c80b281c0a791ed8942aafcd9ee14e551fd4652d, INT-032 run
48019009279, 714 x 4 = 2856 passed, zero failures/errors/skips, 16 checks.
Independent verification run 48019882268: 76 primary members verified.
Archive 010 commit 623e1a039b7fcd36bd6a8743065df98a2ad7126d;
append-only audit run 48032266980 passed.
E9-F01 CLOSED: Ruff C408 in test helper, iteration 1, INT-029 FAILED,
INT-030 PASSED; originals archived in package 008 f395a1193e362a0830281ef425124fb72928db59.
E9-F02 CLOSED for documented conflict identity alias/replacement defect:
iteration 1, INT-032 PASSED; archive 010.
INT-031 supplementary regression 655 x 4 passed, archive 009
da348194e41dc4c48947f416e837fc810c52bec0.
SC37 semantic no-op apply verified by INT-032.
Accepted migration is 009 at final tested target. Prior disposable schema-9
candidates must be recreated; never rewrite checksums or ledger.
Migrations 001–008 and runtime unchanged. Schema 9 remains blocked at
normal startup. No authorization for PROD, CLI, firmware or API v2 changes.
S1 retention limited; original reports and passports in S2, conclusions S3.
E9.3 authorized for design and implementation under approved architecture;
unsettled decisions to be reviewed separately. E9 overall remains open.
