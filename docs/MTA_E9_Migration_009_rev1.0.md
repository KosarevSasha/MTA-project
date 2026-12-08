# E9.2 — migration 009, rev 1.0

2026-12-08. SC31–SC35 and E9.2 plan approved.
SC31: prevent UPDATE, DELETE and duplicate INSERT including OR REPLACE.
SC32: refuse noninteger/negative legacy stock, no repair.
SC33: integer revision range, overflow rejected; service increment/overflow
implementation remains E9.3.
SC34: optional conflict/gap references must exist and match device.
SC35: verify old columns, zero revision and empty corrections before COMMIT;
normal schema-9 inspection does not require zero/empty.
Initial package adds 009 and reference, manifest, migration validation,
inventory quantity guards, targeted storage tests, explicit legacy fixture
targets and latest-wheel check. UUID lowercase canonical representation,
SQL ASCII whitespace and UTC shape guards; semantic timestamp and Unicode
whitespace checks in inspector and future service. SQL affinity may coerce
input; strict incoming types remain service responsibility. No service
revision increment or CLI implemented; schema 9 remains startup-blocked.
Reference links checked at INSERT and inspection; audit parent mutation and
additional concurrency/COMMIT failure cases in next package.
Existing migrations 001–008 unchanged. No PROD operations.
