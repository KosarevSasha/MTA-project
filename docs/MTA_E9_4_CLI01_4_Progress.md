# CLI-01.4 — integration test increment and remaining gates
2026-12-09. Base 674cd4dedee9492dcfac09f6f99cb060522ae7a4.
Adds seven tests with real disposable schema-10 databases, existing migration
fixtures and real maintenance lock; only OS authorization is substituted.
Covers preview/history/apply/replay, isolation, busy lock, changed target,
core identity mismatch, preflight failure, interruption before service and
after commit. This does not constitute actual OS authorization evidence.
No tests executed: local environment has Python 3.13.5, repository requires
>=3.14; GitHub clone unavailable from local runtime. MTR not registered.
Windows ACL implementation remains blocked on explicit policy approval
(section in CLI01_2_Progress); no unsafe fallback. Proposed policy: trusted
SYSTEM/Administrators owner, local NTFS, conservative denial of any untrusted
mutation/delete/ACL/owner rights, including inherited ACEs and parent
delete-child, no reparse points, no null DACL/unknown ACE types.
Before MTR candidate: implement Windows policy, real OS config provisioning
and tests, static checks/wheel, lock timing. No HTTP schema admission changes.
