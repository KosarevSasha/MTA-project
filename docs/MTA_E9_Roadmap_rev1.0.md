# E9 — STOCK_CORRECTION, engineering roadmap

2026-12-08. Chief engineer approved E9.0, transfer of CI-F01/F02 and roadmap.
Base: E8 acceptance 3a812060f83014646a2c21204690c59fb4094c46; tag v1.6-diag-e8-complete unchanged.
E9.0 transfers only tests/virtualmta.py (POSIX terminal restore guard) and
tests/check_migration_wheel.py (resolved paths and module provenance)
from approved MTR pilot target 86ad29a15727ea1645f2f82bde49749d930c7a4b. No pilot workflows or diagnostics
transferred. No runtime, migration or PROD changes.

E9.0 acceptance pending MTR L4 RELEASE: Windows 2025 and Ubuntu 26.04,
HTTP schemas 6/8, exactly 605 tests each, zero failures/errors/skips,
Ruff, ty and wheel smoke. Register exact trusted target before request;
retain MTR evidence and human acceptance. MTR MVP limitations apply.

## Approved roadmap
- E9.0: CI-F01/F02 transfer and baseline MTR testing.
- E9.1: detailed STOCK_CORRECTION architecture based on approved DB3/DB7.
- E9.2: table and migration 009 design.
- E9.3: Correction Service.
- E9.4: engineering CLI and authorization.
- E9.5: targeted MTR tests.
- E9.6: concurrency, idempotency and atomicity.
- E9.7: engineering audit.
- E9.8: L4 regression, acceptance and checkpoint tag.

Detailed design requires separate approval. No production authorization.
