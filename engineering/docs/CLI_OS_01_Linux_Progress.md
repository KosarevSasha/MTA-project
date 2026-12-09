# CLI-OS-01.2 — Linux scenario implementation increment
2026-12-09. Adds Linux scenario driver, not yet executable as standalone
workflow. Mandatory OS-01..12 represented by 14 subcases (OS-11 split).
Real runuser process, empty environment, actual PTY stdin and prompt
synchronization; snapshot all tables and sqlite_master; exact exit/status.
No application changes or mocked authorization. The standalone entry point
deliberately refuses execution until trusted bootstrap is implemented.
Next: root-owned wheel/venv installation, fresh VM preflight, group and DB
permissions, identity and privilege evidence, cleanup and evidence manifest.
OS-11 history/replay record equivalence, supplemental native protection cases,
timing measurements and full report identity still need implementation.
No execution or acceptance claimed. No existing host modified.
