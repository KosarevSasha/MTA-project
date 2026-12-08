# E9.2 engineering audit — rev 1.0

2026-12-08. Audited target 21806d64479764d064bd1df49f5167d28282e8bc.
Evidence: INT-031 PASSED, 655 x 4 = 2620, 16 checks, 76 independently
verified primary members. Archive 009 da348194e41dc4c48947f416e837fc810c52bec0.
E9-F01: correction verified and archived in package 008, recommend formal closure.
Tree comparison against E9.1 ecf1fd0a6aa25dbd2d3946f35c9eaadd858ba826:
14 changed/new files, no deletions; baseline, migrations 001–008, runtime and API unchanged.
Schema 9 admission still blocked; startup test and old HTTP 6/8 regression passed.
SC31–SC35 implemented and tested within stated coverage; SC34 residual defect below.
Reference SQL is byte-identical to additive migration SQL: separate resource,
not independently authored DDL. Existing structural comparison and tests remain valid;
independent specification review is a distinct assurance step.

## E9-F02 — referenced conflict identity guard bypass
BEFORE UPDATE OF conflict_id,device_id does not fire for UPDATE rowid,
although INTEGER PRIMARY KEY is an alias of rowid. With foreign_keys=OFF,
a referenced conflict ID can be changed through rowid.
Second variant: UPDATE OR REPLACE of a different row to a referenced conflict_id
can replace the target with recursive_triggers=OFF even with foreign_keys=ON.
Both mechanisms reproduced in isolated in-memory SQLite 3.46.1 using analogous
minimal tables and guards, not the complete MTA schema; require full-schema tests.
Proposed correction: BEFORE UPDATE without column filter, checking both
source identity and destination ID collision with referenced conflict;
retain insert/delete guards. Audit equivalent paths in gap guards.
Test rowid/_rowid_/oid aliases, UPDATE OR REPLACE and FK/recursive trigger settings.
Do not rewrite historical migrations; 009 remains unreleased.

## E9.2 audit observation
apply_pending on already current schema checks schema, SQLite integrity and
sequences but does not invoke semantic stock inspection. inspect() does.
Propose checking schema-9 semantic integrity on no-op apply, with regression
test of malformed calendar metadata (SQL shape accepted but inspector rejects).
No auto repair. Separate from E9-F02; scope decision pending.

E9.2 not ready for final acceptance until residual issues addressed.
No runtime/service/CLI changes, no PROD operations. E9.0 formal acceptance open.
