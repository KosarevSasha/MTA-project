# CLI-OS-01.3 — Windows native launcher increment
2026-12-09. Adds noninteractive ProcessStartInfo credential launch and native
process-token probe, separate from server identity provider. No shell
interpolation, arguments passed individually, cleared environment, optional
identity spoof fixture, separate stdout/stderr, timeout and process-tree
termination. Password remains in memory; no password arguments or artifacts.
Probe checks TokenUser, TokenGroups (including deny-only admin SID),
TokenElevation and TokenIntegrityLevel; compares with actual CLI identity.
Probe is a separate process under the same launch configuration, not proof
of each individual CLI process token; actual correction actor and record
must also be verified. No console support yet: redirected stdin is
intentionally noninteractive. OS-09 requires a separate native console
launcher; must not substitute --yes or mock isatty.
Not executed on Windows. ProcessStartInfo credential behavior, secondary
logon availability, output handling and access to relocated runtime must be
confirmed on hosted VM. No changes to server, MTR core or actual installation.
