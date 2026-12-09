# CLI-OS-01.3 — Windows provisioning increment
2026-12-09. Linux practical acceptance recorded separately.
Adds PowerShell 7 provisioning primitives for windows-2025 hosted VM.
Five standard local users with real SID and ephemeral in-memory credentials.
Fixed configuration path C:\ProgramData\MTA; separate stand C:\MTA-CLI-OS-01.
Explicit protected ACLs on created fixture objects only; never alter system
ancestors to satisfy the CLI. Capture owner/SID/SDDL and attributes.
Atomic config replacement uses protected temporary file and .NET move.
Not a runnable bootstrap yet; no accounts or ACLs actually created.
Next: installed pinned Python runtime, DB fixture seeding, process launcher with
real non-elevated token evidence, native console synchronization for OS-09,
negative ACL/reparse cases, report and workflow. Need validate PowerShell
cmdlet signatures, actual parent ACL compatibility and token behavior on VM.
No server/MTR core changes. No credentials in artifacts.
