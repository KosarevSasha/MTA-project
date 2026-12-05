"""Baseline registration must preserve the existing commercial history."""

import sqlite3
from contextlib import closing

import pytest

from mta_project.maintenance.migrations import (
    BASELINE_FILES,
    ROOT,
    MigrationError,
    apply_baseline,
    inspect,
)


@pytest.fixture
def legacy(tmp_path):
    path = tmp_path / "legacy.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        for script in BASELINE_FILES:
            conn.executescript((ROOT / script).read_text(encoding="utf-8"))
        conn.execute("INSERT INTO devices (device_id) VALUES ('MTA-001')")
        conn.execute("INSERT INTO products (product_id) VALUES ('COLA')")
        conn.execute("INSERT INTO inventory VALUES ('MTA-001', 'COLA', 7)")
    return path


def test_read_only_inspection(legacy):
    before = legacy.read_bytes()
    assert inspect(legacy) == 0
    assert legacy.read_bytes() == before


def test_register_and_backup(legacy, tmp_path):
    backup = tmp_path / "backup.db"
    assert apply_baseline(legacy, backup)
    assert inspect(legacy) == 1
    assert inspect(backup) == 0
    for path in (legacy, backup):
        with closing(sqlite3.connect(path)) as conn:
            assert conn.execute("SELECT * FROM inventory").fetchall() == [
                ("MTA-001", "COLA", 7)
            ]
    assert not apply_baseline(legacy, tmp_path / "unused.db")
    assert not (tmp_path / "unused.db").exists()


def test_missing_database_not_created(tmp_path):
    missing = tmp_path / "missing.db"
    with pytest.raises(sqlite3.OperationalError):
        inspect(missing)
    with pytest.raises(sqlite3.OperationalError):
        apply_baseline(missing, tmp_path / "backup.db")
    assert not missing.exists()


def test_unknown_schema_refused(legacy, tmp_path):
    with closing(sqlite3.connect(legacy)) as conn, conn:
        conn.execute("CREATE TABLE unexpected (x INTEGER)")
    with pytest.raises(MigrationError, match="Unrecognized"):
        apply_baseline(legacy, tmp_path / "backup.db")
    assert not (tmp_path / "backup.db").exists()


def test_existing_backup_not_overwritten(legacy, tmp_path):
    backup = tmp_path / "backup.db"
    backup.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        apply_baseline(legacy, backup)
    assert backup.read_bytes() == b"keep"
    assert inspect(legacy) == 0


def test_modified_checksum_refused(legacy, tmp_path):
    apply_baseline(legacy, tmp_path / "backup.db")
    with closing(sqlite3.connect(legacy)) as conn, conn:
        conn.execute("UPDATE schema_migrations SET checksum = 'changed'")
    with pytest.raises(MigrationError, match="checksum"):
        inspect(legacy)


def test_invalid_foreign_key_refused(legacy, tmp_path):
    with closing(sqlite3.connect(legacy)) as conn, conn:
        conn.execute("INSERT INTO inventory VALUES ('unknown', 'COLA', 1)")
    with pytest.raises(MigrationError, match="Foreign key"):
        apply_baseline(legacy, tmp_path / "backup.db")
    assert not (tmp_path / "backup.db").exists()


@pytest.mark.parametrize("line_ending", ["\n", "\r\n"])
def test_baseline_accepts_cross_platform_line_endings(tmp_path, line_ending):
    scripts_root = tmp_path / "scripts"
    scripts_root.mkdir()
    path = tmp_path / "legacy.db"
    with closing(sqlite3.connect(path)) as conn:
        for name in BASELINE_FILES:
            sql = (ROOT / name).read_text(encoding="utf-8")
            (scripts_root / name).write_bytes(
                sql.replace("\n", line_ending).encode("utf-8")
            )
            other = "\r\n" if line_ending == "\n" else "\n"
            conn.executescript(sql.replace("\n", other))
    assert inspect(path, root=scripts_root) == 0
    assert apply_baseline(path, tmp_path / "backup.db", root=scripts_root)
    assert inspect(path, root=scripts_root) == 1
