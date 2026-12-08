"""Explicit migration targets for legacy service regression tests."""

import shutil
from pathlib import Path

from mta_project.maintenance.migrations import RESOURCE_ROOT, apply_pending


def _migrate_to(path: Path, backup: Path, version: int) -> list[int]:
    root = backup.parent / (backup.stem + f"-schema{version}-resources")
    shutil.copytree(RESOURCE_ROOT, root)
    for script in (root / "migrations" / "operational").glob("*.sql"):
        if int(script.name[:3]) > version:
            script.unlink()
    return apply_pending(path, backup, root=root)


def migrate_to_six(path: Path, backup: Path) -> list[int]:
    return _migrate_to(path, backup, 6)


def migrate_to_seven(path: Path, backup: Path) -> list[int]:
    return _migrate_to(path, backup, 7)


def migrate_to_eight(path: Path, backup: Path) -> list[int]:
    return _migrate_to(path, backup, 8)


def migrate_to_nine(path: Path, backup: Path) -> list[int]:
    return _migrate_to(path, backup, 9)
