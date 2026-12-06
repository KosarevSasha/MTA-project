"""Explicit pre-E8 migration target for legacy service regression tests."""

import shutil
from pathlib import Path

from mta_project.maintenance.migrations import RESOURCE_ROOT, apply_pending


def migrate_to_six(path: Path, backup: Path) -> list[int]:
    root = backup.parent / (backup.stem + "-schema6-resources")
    shutil.copytree(RESOURCE_ROOT, root)
    for script in (root / "migrations" / "operational").glob("007_*.sql"):
        script.unlink()
    return apply_pending(path, backup, root=root)
