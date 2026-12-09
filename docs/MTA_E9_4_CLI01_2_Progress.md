# CLI-01.1 / CLI-01.2 — second implementation increment
2026-12-09. Base bbbfb612396afc3f4a079391e89078a6b626f960.
Native Windows TokenUser SID via ctypes; reject thread impersonation and errors.
Windows protected-config reading remains deliberately DENY until ACL policy is
agreed and implemented. No claim of working Windows CLI authorization.
Binding reads separate protected environment JSON, verifies absolute canonical
existing regular files and rejects same-file identities across environments.
AuthorizedTarget adds optional expected_identity for old trusted CS-01 fixtures;
new binding always supplies it. Core checks expected identity before open and
retains existing transaction checks; not protection against adversarial TOCTOU.
Public migrations.validate_schema(conn) preserves existing schema/ledger logic.
No changes to SQL resources, Event/Inventory Service, HTTP or firmware.
Added binding tests; not executed. No MTR registration or run.
Proposed Windows ACL policy for approval: local NTFS only, trusted owner SYSTEM
or built-in Administrators, reject null DACL and unrecognized ACE types;
inspect effective applicable allow ACEs conservatively (deny ACEs cannot rescue
an unsafe allow), reject mutation/ownership/ACL/delete rights for any other SID,
including inherited grants and parent delete-child. Reject reparse points.
Existing ancestor directories may allow creation of unrelated children provided
they cannot delete/replace the protected next path component or change their
own ACL/owner; the dedicated MTA directory and configuration files must not
allow untrusted writes or creation. Exact policy and installation provisioning
require verification on Windows before enabling reading. No fallback or test
runtime override. Remaining CLI-01.1: ACL implementation/tests. CLI-01.2:
identity swap and lock tests, schema validation timing. CLI-01.3 not implemented.
