# CLI-OS-01 Linux pilot — preparation and execution request
2026-12-09. Candidate 4664f8512d853e970362dfa155462648889009b2.
Adds FS-01 symlink, FS-02 non-root owner, FS-03 absent registry; cooperative
maintenance busy and real SQLite writer contention. 19 CLI subcases expected.
Adds an uncontended BEGIN-to-COMMIT SQL trace interval on a separate fixture
with trusted callback and instrumented connect; not exact lock hold time.
Actor evidence, OS/tool metadata, wheel hash, SHA256SUMS and original report.
Pilot workflow runs only on GitHub-hosted Ubuntu and fixed trusted target.
No production config touched. Windows remains unimplemented. This is a
preliminary Linux-only pilot, not the combined acceptance workflow.
Known limitations: command wall time includes startup/auth/validation;
trace timestamps precede statement completion. No absolute timing criterion
invented. Package and PTY bootstrap feasibility must be established by run.
