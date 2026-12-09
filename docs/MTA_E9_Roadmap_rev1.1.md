# E9 / prototype engineering server — revised roadmap rev 1.1 (SC108)
2026-12-09. SC108 approved; this document specifies proposed execution order,
not additional deployment permission or acceptance. Prior E9 roadmap rev1.0 retained.

## Priority 0 — preserve work and establish usable baseline
Archive original MTR INT-040/041 and CLI-OS evidence, exact SHAs and limitations.
Keep accepted E8 HTTP schema 6/8 baseline available for diagnostics.
Keep E9 schema-10 correction candidate separate, no HTTP admission change.
Identify actual current firmware/protocol, server interfaces, diagnostic storage,
and monitoring capabilities from repository and real apparatus configuration.
Do not assume which diagnostic functions are already implemented or tested.

## Priority 1 — minimal engineering observation loop
Inventory actual interfaces and gaps (read-only audit first).
Define one reproducible DEV/TEST scenario: controller event/request -> server
receipt -> processing result -> response/ack -> diagnostic timeline, including
correlation identifiers, timestamps, sequence, duplicates and disconnects.
Payment terminal visibility only to extent actual firmware/protocol exposes it;
do not infer terminal events from unrelated server records. Redact credentials
and payment-sensitive data. No payment initiation or external deployment.
Reuse existing Monitor, logs and diagnostic DB; implement only missing
observability necessary for the real prototype, with narrow tests.
Start local/isolated engineering server using already supported schema and
document launch, connection settings, observation and troubleshooting. Real
hardware connection requires agreed target/network and non-commerce setup.

## Priority 2 — practical bench trials
First baseline healthy interaction, then controlled disconnect/reconnect,
duplicates, out-of-order events and failure reproduction as supported by protocol.
Capture evidence, compare expected/actual, prioritize defects blocking engineering.
Use MTR for targeted regression and preserve accepted safety gates.
No invented transactions or stock adjustments merely to match observations.

## E9 continuation — only as needed for prototype
E9.4 expanded authorization/Windows qualification DEFERRED; Linux practical
acceptance remains scoped. No final CLI acceptance. Existing CLI not weakened.
E9.5 targeted tests and E9.6 concurrency/atomicity remain mandatory before
acceptance of stock correction; schedule ahead of any real correction use,
otherwise can proceed separately from read-only diagnostic work.
E9.7 audit and E9.8 L4 acceptance/tag remain required for E9 completion;
do not claim E9 complete or relax criteria. Schema-10 matrix/admission separate.
Return to deferred roles/ACL/OS-09 before external operators or industrial use.

## Next concrete task
Read-only repository audit of existing diagnostic server/Monitor, firmware
protocol and local run instructions, then propose a short gap list and first
bench scenario. Chief engineer selects hardware connection and any necessary
new implementation. No production changes.
