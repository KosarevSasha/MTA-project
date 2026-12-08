"""Baseline registration must preserve the existing commercial history."""

import shutil
import sqlite3
from contextlib import closing

import pytest
from schema_fixtures import migrate_to_eight, migrate_to_seven, migrate_to_six

from mta_project.maintenance.migrations import (
    BASELINE_FILES,
    RESOURCE_ROOT,
    ROOT,
    MigrationError,
    apply_baseline,
    apply_pending,
    discover,
    inspect,
    plan,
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


@pytest.mark.parametrize("apply", [apply_baseline, apply_pending])
def test_missing_database_not_created(tmp_path, apply):
    missing = tmp_path / "missing.db"
    with pytest.raises(sqlite3.OperationalError):
        inspect(missing)
    with pytest.raises(sqlite3.OperationalError):
        apply(missing, tmp_path / "backup.db")
    assert not missing.exists()
    assert not (tmp_path / "backup.db").exists()
    assert not (tmp_path / "missing.db.maintenance.lock").exists()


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
    (scripts_root / "migrations" / "operational").mkdir(parents=True)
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


@pytest.fixture
def migration_root(tmp_path):
    root = tmp_path / "migration-root"
    directory = root / "migrations" / "operational"
    directory.mkdir(parents=True)
    for name in BASELINE_FILES:
        (root / name).write_bytes((ROOT / name).read_bytes())
    return root, directory


def test_ordered_migrations(legacy, tmp_path, migration_root):
    root, directory = migration_root
    (directory / "002_first.sql").write_text(
        "CREATE TABLE example (value TEXT); INSERT INTO example VALUES ('a;b');"
    )
    (directory / "003_second.sql").write_text(
        "ALTER TABLE example ADD COLUMN extra INTEGER;"
    )
    apply_baseline(legacy, tmp_path / "base.db", root=root)
    assert plan(legacy, root=root) == [2, 3]
    assert apply_pending(legacy, tmp_path / "before.db", root=root) == [2, 3]
    assert inspect(legacy, root=root) == 3
    assert inspect(tmp_path / "before.db", root=root) == 1
    assert plan(legacy, root=root) == []
    assert apply_pending(legacy, tmp_path / "unused.db", root=root) == []
    assert not (tmp_path / "unused.db").exists()
    with closing(sqlite3.connect(legacy)) as conn:
        assert conn.execute("SELECT * FROM example").fetchall() == [("a;b", None)]


def test_failed_migration_rolls_back_and_stops(legacy, tmp_path, migration_root):
    root, directory = migration_root
    (directory / "002_first.sql").write_text("CREATE TABLE example (x INTEGER);")
    (directory / "003_broken.sql").write_text(
        "ALTER TABLE example ADD COLUMN y INTEGER; INSERT INTO missing VALUES (1);"
    )
    (directory / "004_later.sql").write_text("CREATE TABLE later (x INTEGER);")
    apply_baseline(legacy, tmp_path / "base.db", root=root)
    with pytest.raises(sqlite3.OperationalError):
        apply_pending(legacy, tmp_path / "before.db", root=root)
    assert inspect(legacy, root=root) == 2
    assert plan(legacy, root=root) == [3, 4]
    with closing(sqlite3.connect(legacy)) as conn:
        assert [row[1] for row in conn.execute("PRAGMA table_info(example)")] == ["x"]
        assert conn.execute(
            "SELECT name FROM sqlite_schema WHERE name = 'later'"
        ).fetchone() is None


@pytest.mark.parametrize("sql", [
    "COMMIT;",
    "SAVEPOINT hidden;",
    "PRAGMA foreign_keys = OFF;",
    "DELETE FROM schema_migrations;",
])
def test_migration_cannot_bypass_transaction(legacy, tmp_path, migration_root, sql):
    root, directory = migration_root
    (directory / "002_bad.sql").write_text("CREATE TABLE example (x INTEGER);" + sql)
    apply_baseline(legacy, tmp_path / "base.db", root=root)
    with pytest.raises(sqlite3.DatabaseError):
        apply_pending(legacy, tmp_path / "before.db", root=root)
    assert inspect(legacy, root=root) == 1


def test_migration_version_gap_refused(migration_root):
    root, directory = migration_root
    (directory / "003_skip.sql").write_text("SELECT 1;")
    with pytest.raises(MigrationError, match="consecutive"):
        discover(root)


def test_applied_script_change_refused(legacy, tmp_path, migration_root):
    root, directory = migration_root
    script = directory / "002_first.sql"
    script.write_text("CREATE TABLE example (x INTEGER);")
    apply_baseline(legacy, tmp_path / "base.db", root=root)
    apply_pending(legacy, tmp_path / "before.db", root=root)
    script.write_text("CREATE TABLE example (x TEXT);")
    with pytest.raises(MigrationError, match="checksum"):
        inspect(legacy, root=root)


@pytest.fixture
def historical(legacy):
    with closing(sqlite3.connect(legacy)) as conn, conn:
        for index, price in [(1, 100), (2, 200)]:
            event_id = f"E{index}"
            session_id = f"S{index}"
            conn.execute(
                "INSERT INTO events (event_id, device_id, event_type, session_id, created_at, data) VALUES (?, 'MTA-001', 'SALE', ?, "
                "'2026-12-05T10:00:00Z', '{}')",
                (event_id, session_id),
            )
            conn.execute(
                "INSERT INTO sales (session_id, device_id, product_id, price, "
                "payment, dispense, sold_at, event_id) VALUES "
                "(?, 'MTA-001', 'COLA', ?, 'SUCCESS', 'SUCCESS', "
                "'2026-12-05T10:00:00Z', ?)",
                (session_id, price, event_id),
            )
        conn.execute(
            "INSERT INTO events (event_id, device_id, event_type, session_id, created_at, data) VALUES ('F1', 'MTA-001', 'ERROR_SET', NULL, "
            "'2026-12-05T10:00:00Z', '{}')"
        )
        conn.execute(
            "INSERT INTO device_errors (device_id, error_code, occurred_at, "
            "set_event_id) VALUES ('MTA-001', 'TEST', "
            "'2026-12-05T10:00:00Z', 'F1')"
        )
    return legacy


@pytest.mark.parametrize(("sql", "table"), [
    ("UPDATE sales SET price = 300 - price;", "sales"),
    ("DELETE FROM sales WHERE sale_id = 1;", "sales"),
    ("UPDATE inventory SET quantity = 6;", "inventory"),
    ("UPDATE events SET data = '{\"changed\":true}';", "events"),
    ("UPDATE devices SET name = 'changed';", "devices"),
    ("UPDATE products SET name = 'changed';", "products"),
    ("UPDATE device_errors SET error_code = 'OTHER';", "device_errors"),
    ("ALTER TABLE devices DROP COLUMN location;", "devices"),
])
def test_preservation_refuses_changes(historical, tmp_path, migration_root, sql, table):
    root, directory = migration_root
    (directory / "002_change.sql").write_text(sql, encoding="utf-8")
    apply_baseline(historical, tmp_path / "base.db", root=root)
    with pytest.raises(MigrationError, match=f"Data preservation failed: {table}"):
        apply_pending(historical, tmp_path / "before.db", root=root)
    assert inspect(historical, root=root) == 1
    with closing(sqlite3.connect(historical)) as conn:
        assert conn.execute("SELECT price FROM sales ORDER BY sale_id").fetchall() == [
            (100,), (200,)
        ]
        assert conn.execute("SELECT quantity FROM inventory").fetchone() == (7,)


def test_preservation_allows_new_columns(historical, tmp_path, migration_root):
    root, directory = migration_root
    (directory / "002_extend.sql").write_text(
        "ALTER TABLE sales ADD COLUMN received_at TEXT; "
        "ALTER TABLE events ADD COLUMN api_version INTEGER DEFAULT 1;",
        encoding="utf-8",
    )
    apply_baseline(historical, tmp_path / "base.db", root=root)
    assert apply_pending(historical, tmp_path / "before.db", root=root) == [2]
    assert inspect(historical, root=root) == 2
    with closing(sqlite3.connect(historical)) as conn:
        assert conn.execute(
            "SELECT price, received_at FROM sales ORDER BY sale_id"
        ).fetchall() == [(100, None), (200, None)]


@pytest.mark.parametrize("sql", [
    "UPDATE SCHEMA_MIGRATIONS SET applied_at = 'changed';",
    "UPDATE Schema_Migrations SET server_version = 'changed';",
    "DELETE FROM SCHEMA_MIGRATIONS;",
])
def test_ledger_case_insensitive_guard(legacy, tmp_path, migration_root, sql):
    root, directory = migration_root
    (directory / "002_bad.sql").write_text(sql, encoding="utf-8")
    apply_baseline(legacy, tmp_path / "base.db", root=root)
    with closing(sqlite3.connect(legacy)) as conn:
        before = conn.execute("SELECT * FROM schema_migrations").fetchall()
    with pytest.raises(sqlite3.DatabaseError):
        apply_pending(legacy, tmp_path / "backup.db", root=root)
    assert inspect(legacy, root=root) == 1
    with closing(sqlite3.connect(legacy)) as conn:
        assert conn.execute("SELECT * FROM schema_migrations").fetchall() == before


def test_sequence_reduction_refused(historical, tmp_path, migration_root):
    root, directory = migration_root
    with closing(sqlite3.connect(historical)) as conn, conn:
        conn.execute("UPDATE sqlite_sequence SET seq = 130 WHERE name = 'sales'")
    (directory / "002_bad.sql").write_text(
        "UPDATE sqlite_sequence SET seq = 2 WHERE name = 'sales';",
        encoding="utf-8",
    )
    apply_baseline(historical, tmp_path / "base.db", root=root)
    with pytest.raises(MigrationError, match="AUTOINCREMENT sequence reduced: sales"):
        apply_pending(historical, tmp_path / "backup.db", root=root)
    assert inspect(historical, root=root) == 1
    with closing(sqlite3.connect(historical)) as conn:
        assert conn.execute(
            "SELECT seq FROM sqlite_sequence WHERE name = 'sales'"
        ).fetchone() == (130,)


def test_sequence_preserved_on_extension(historical, tmp_path, migration_root):
    root, directory = migration_root
    with closing(sqlite3.connect(historical)) as conn, conn:
        conn.execute("UPDATE sqlite_sequence SET seq = 130 WHERE name = 'sales'")
    (directory / "002_extend.sql").write_text(
        "ALTER TABLE sales ADD COLUMN received_at TEXT;", encoding="utf-8"
    )
    apply_baseline(historical, tmp_path / "base.db", root=root)
    assert apply_pending(historical, tmp_path / "backup.db", root=root) == [2]
    for path in (historical, tmp_path / "backup.db"):
        with closing(sqlite3.connect(path)) as conn:
            assert conn.execute(
                "SELECT seq FROM sqlite_sequence WHERE name = 'sales'"
            ).fetchone() == (130,)


REBUILD_EVENTS = """
CREATE TABLE events_new (
    event_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL REFERENCES devices(device_id),
    event_type TEXT NOT NULL,
    session_id TEXT,
    created_at TEXT,
    data TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(data))
);
INSERT INTO events_new SELECT * FROM events;
DROP TABLE events;
ALTER TABLE events_new RENAME TO events;
"""


def test_rebuild_parent_preserves_children(historical, tmp_path, migration_root):
    root, directory = migration_root
    with closing(sqlite3.connect(historical)) as conn, conn:
        conn.execute("UPDATE sqlite_sequence SET seq = 130 WHERE name = 'sales'")
    (directory / "002_rebuild.sql").write_text(
        "-- mta: rebuild\n" + REBUILD_EVENTS, encoding="utf-8"
    )
    apply_baseline(historical, tmp_path / "base.db", root=root)
    assert apply_pending(historical, tmp_path / "backup.db", root=root) == [2]
    assert inspect(historical, root=root) == 2
    with closing(sqlite3.connect(historical)) as conn, conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT COUNT(*) FROM sales").fetchone() == (2,)
        assert conn.execute("SELECT COUNT(*) FROM device_errors").fetchone() == (1,)
        assert conn.execute(
            "SELECT seq FROM sqlite_sequence WHERE name = 'sales'"
        ).fetchone() == (130,)
        conn.execute(
            "INSERT INTO events (event_id, device_id, event_type, session_id, created_at, data) VALUES ('NEW', 'MTA-001', 'LOAD', NULL, NULL, '{}')"
        )


def test_rebuild_without_directive_refused(historical, tmp_path, migration_root):
    root, directory = migration_root
    (directory / "002_rebuild.sql").write_text(REBUILD_EVENTS, encoding="utf-8")
    apply_baseline(historical, tmp_path / "base.db", root=root)
    with pytest.raises(sqlite3.IntegrityError):
        apply_pending(historical, tmp_path / "backup.db", root=root)
    assert inspect(historical, root=root) == 1


def test_rebuild_orphan_rolls_back(historical, tmp_path, migration_root):
    root, directory = migration_root
    (directory / "002_rebuild.sql").write_text(
        "-- mta: rebuild\n" + REBUILD_EVENTS + "DELETE FROM events WHERE event_id = 'E1';",
        encoding="utf-8",
    )
    apply_baseline(historical, tmp_path / "base.db", root=root)
    with pytest.raises(MigrationError, match="Foreign key"):
        apply_pending(historical, tmp_path / "backup.db", root=root)
    assert inspect(historical, root=root) == 1
    with closing(sqlite3.connect(historical)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone() == (3,)


def test_rebuild_cannot_control_pragmas(historical, tmp_path, migration_root):
    root, directory = migration_root
    (directory / "002_rebuild.sql").write_text(
        "-- mta: rebuild\nPRAGMA foreign_keys = OFF;", encoding="utf-8"
    )
    apply_baseline(historical, tmp_path / "base.db", root=root)
    with pytest.raises(sqlite3.DatabaseError):
        apply_pending(historical, tmp_path / "backup.db", root=root)
    assert inspect(historical, root=root) == 1


@pytest.mark.parametrize("fail", [False, True])
def test_rebuild_transaction_restores_foreign_keys(fail):
    from mta_project.maintenance.migrations import _migration_transaction

    with closing(sqlite3.connect(":memory:")) as conn:
        if fail:
            with pytest.raises(RuntimeError), _migration_transaction(conn, rebuild=True):
                assert conn.execute("PRAGMA foreign_keys").fetchone() == (0,)
                raise RuntimeError("interrupted")
        else:
            with _migration_transaction(conn, rebuild=True):
                assert conn.execute("PRAGMA foreign_keys").fetchone() == (0,)
        assert conn.execute("PRAGMA foreign_keys").fetchone() == (1,)
        assert not conn.in_transaction


REBUILD_SALES = """-- mta: rebuild
CREATE TABLE sales_new (
    sale_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    device_id TEXT NOT NULL REFERENCES devices(device_id),
    product_id TEXT NOT NULL REFERENCES products(product_id),
    price INTEGER NOT NULL CHECK (price > 0),
    payment TEXT NOT NULL,
    dispense TEXT NOT NULL,
    sold_at TEXT NOT NULL,
    event_id TEXT NOT NULL UNIQUE REFERENCES events(event_id),
    UNIQUE (device_id, session_id)
);
INSERT INTO sales_new SELECT * FROM sales;
DROP TABLE sales;
ALTER TABLE sales_new RENAME TO sales;
CREATE INDEX sales_device_time ON sales (device_id, sold_at DESC);
"""


def _insert_sale(conn, device, event, session, sale_id=None):
    conn.execute(
        "INSERT INTO events (event_id, device_id, event_type, session_id, created_at, data) VALUES (?, ?, 'SALE', ?, "
        "'2026-12-05T10:00:00Z', '{}')",
        (event, device, session),
    )
    return conn.execute(
        "INSERT INTO sales VALUES (?, ?, ?, 'COLA', 100, 'SUCCESS', "
        "'SUCCESS', '2026-12-05T10:00:00Z', ?)",
        (sale_id, session, device, event),
    ).lastrowid


@pytest.mark.parametrize("preserve_sequence", [True, False])
def test_rebuild_sales_high_water_mark(
    historical, tmp_path, migration_root, preserve_sequence
):
    root, directory = migration_root
    with closing(sqlite3.connect(historical)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        assert _insert_sale(conn, "MTA-001", "OLD", "OLD", 130) == 130
        conn.execute("DELETE FROM sales WHERE sale_id = 130")
        before = conn.execute("SELECT * FROM sales ORDER BY sale_id").fetchall()
    sql = REBUILD_SALES
    if preserve_sequence:
        sql = sql.replace(
            "DROP TABLE sales;",
            "UPDATE sqlite_sequence SET seq = MAX(seq, "
            "(SELECT seq FROM sqlite_sequence WHERE name = 'sales')) "
            "WHERE name = 'sales_new';\nDROP TABLE sales;",
        )
    (directory / "002_sales.sql").write_text(sql, encoding="utf-8")
    apply_baseline(historical, tmp_path / "base.db", root=root)
    if preserve_sequence:
        assert apply_pending(historical, tmp_path / "backup.db", root=root) == [2]
        assert inspect(historical, root=root) == 2
    else:
        with pytest.raises(MigrationError, match="AUTOINCREMENT sequence reduced: sales"):
            apply_pending(historical, tmp_path / "backup.db", root=root)
        assert inspect(historical, root=root) == 1
    with closing(sqlite3.connect(historical)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT * FROM sales ORDER BY sale_id").fetchall() == before
        assert conn.execute(
            "SELECT seq FROM sqlite_sequence WHERE name = 'sales'"
        ).fetchone() == (130,)
        if preserve_sequence:
            conn.execute("INSERT INTO devices (device_id) VALUES ('MTA-002')")
            assert _insert_sale(conn, "MTA-002", "NEXT", "S1") == 131
            with pytest.raises(sqlite3.IntegrityError):
                _insert_sale(conn, "MTA-002", "DUP", "S1")
        else:
            assert _insert_sale(conn, "MTA-001", "NEXT", "NEXT") == 131


def test_packaged_baseline_matches_original():
    for name in BASELINE_FILES:
        assert (RESOURCE_ROOT / name).read_text(encoding="utf-8") == (
            ROOT / name
        ).read_text(encoding="utf-8")


def test_packaged_resources_independent_of_cwd(legacy, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert inspect(legacy) == 0
    assert apply_baseline(legacy, tmp_path / "packaged.db")
    assert inspect(legacy) == 1


def test_missing_migration_directory_refused(legacy, tmp_path):
    for name in BASELINE_FILES:
        (tmp_path / name).write_bytes((ROOT / name).read_bytes())
    with pytest.raises(MigrationError, match="Missing operational migration directory"):
        inspect(legacy, root=tmp_path)
    with pytest.raises(MigrationError, match="Missing operational migration directory"):
        apply_baseline(legacy, tmp_path / "backup.db", root=tmp_path)


def test_packaged_manifest_detects_missing_script(tmp_path, monkeypatch):
    from mta_project.maintenance import migrations

    directory = tmp_path / "migrations" / "operational"
    directory.mkdir(parents=True)
    (directory / "manifest.txt").write_text("002_expected.sql\n", encoding="utf-8")
    monkeypatch.setattr(migrations, "RESOURCE_ROOT", tmp_path)
    with pytest.raises(MigrationError, match="manifest mismatch"):
        discover(tmp_path)


def test_data_dependent_migration_uses_independent_schema(
    historical, tmp_path, migration_root
):
    root, directory = migration_root
    schema = "ALTER TABLE sales ADD COLUMN received_at TEXT;"
    (directory / "002_extend.schema.sql").write_text(schema, encoding="utf-8")
    (directory / "002_extend.sql").write_text(
        schema + "CREATE TABLE migration_check (n INTEGER CHECK (n > 0));"
        "INSERT INTO migration_check SELECT COUNT(*) FROM sales;"
        "DROP TABLE migration_check;",
        encoding="utf-8",
    )
    apply_baseline(historical, tmp_path / "base.db", root=root)
    assert apply_pending(historical, tmp_path / "backup.db", root=root) == [2]
    assert inspect(historical, root=root) == 2


def test_reference_mismatch_rolls_back(historical, tmp_path, migration_root):
    root, directory = migration_root
    (directory / "002_extend.sql").write_text(
        "ALTER TABLE sales ADD COLUMN received_at TEXT;", encoding="utf-8"
    )
    (directory / "002_extend.schema.sql").write_text(
        "ALTER TABLE sales ADD COLUMN received_at INTEGER;", encoding="utf-8"
    )
    apply_baseline(historical, tmp_path / "base.db", root=root)
    with pytest.raises(MigrationError, match="Unrecognized operational schema"):
        apply_pending(historical, tmp_path / "backup.db", root=root)
    assert inspect(historical, root=root) == 1
    with closing(sqlite3.connect(historical)) as conn:
        assert "received_at" not in [
            row[1] for row in conn.execute("PRAGMA table_info(sales)")
        ]


@pytest.mark.parametrize("reference_changed", [True, False])
def test_migration_pair_checksum(historical, tmp_path, migration_root, reference_changed):
    root, directory = migration_root
    script = directory / "002_extend.sql"
    reference = directory / "002_extend.schema.sql"
    for path in (script, reference):
        path.write_text("ALTER TABLE sales ADD COLUMN received_at TEXT;", encoding="utf-8")
    apply_baseline(historical, tmp_path / "base.db", root=root)
    assert apply_pending(historical, tmp_path / "backup.db", root=root) == [2]
    changed = reference if reference_changed else script
    with changed.open("a", encoding="utf-8") as file:
        file.write("\n-- changed\n")
    with pytest.raises(MigrationError, match="checksum"):
        inspect(historical, root=root)


def test_orphan_reference_refused(migration_root):
    root, directory = migration_root
    (directory / "002_missing.schema.sql").write_text("SELECT 1;", encoding="utf-8")
    with pytest.raises(MigrationError, match="Orphan reference"):
        discover(root)


def test_packaged_reference_required(tmp_path, monkeypatch):
    from mta_project.maintenance import migrations

    directory = tmp_path / "migrations" / "operational"
    directory.mkdir(parents=True)
    (directory / "002_extend.sql").write_text("SELECT 1;", encoding="utf-8")
    (directory / "manifest.txt").write_text("002_extend.sql\n", encoding="utf-8")
    monkeypatch.setattr(migrations, "RESOURCE_ROOT", tmp_path)
    with pytest.raises(MigrationError, match="Missing reference schema script"):
        discover(tmp_path)


def test_migration_report_success(historical, tmp_path, migration_root):
    import json

    from mta_project.maintenance.reporting import MigrationReport

    root, directory = migration_root
    (directory / "002_extend.sql").write_text(
        "ALTER TABLE sales ADD COLUMN received_at TEXT;", encoding="utf-8"
    )
    apply_baseline(historical, tmp_path / "base.db", root=root)
    report = MigrationReport("test", str(historical), str(tmp_path / "backup.db"))
    assert apply_pending(historical, tmp_path / "backup.db", root=root, report=report) == [2]
    data = json.loads(report.render("json"))
    assert data["outcome"] == "COMMIT"
    assert data["backup_verified"]
    step = data["steps"][0]
    assert (step["from_version"], step["to_version"]) == (1, 2)
    assert step["outcome"] == "COMMIT"
    assert step["checks"]["historical_data"] == "OK"
    for phase in ("before", "after"):
        assert step[phase]["revenue_total"] == 300
        assert step[phase]["revenue_by_device"] == {"MTA-001": 300}
        assert step[phase]["inventory"][0]["quantity"] == 7
        assert step[phase]["tables"]["sales"]["count"] == 2
        assert step[phase]["autoincrement"]["sales"] == 2
    assert "Schema 1 -> 2: COMMIT" in report.render()


def test_migration_report_failure(historical, tmp_path, migration_root):
    from mta_project.maintenance.reporting import MigrationReport

    root, directory = migration_root
    (directory / "002_bad.sql").write_text("UPDATE sales SET price = 999;", encoding="utf-8")
    apply_baseline(historical, tmp_path / "base.db", root=root)
    report = MigrationReport("test", str(historical), str(tmp_path / "backup.db"))
    with pytest.raises(MigrationError, match="Data preservation"):
        apply_pending(historical, tmp_path / "backup.db", root=root, report=report)
    assert report.outcome == "FAILED"
    assert report.backup_verified
    assert report.steps[0]["outcome"] == "NOT_CONFIRMED"
    assert report.steps[0]["after"] is None
    assert inspect(historical, root=root) == 1


def test_baseline_report_and_noop(legacy, tmp_path):
    from mta_project.maintenance.reporting import MigrationReport

    backup = tmp_path / "backup.db"
    report = MigrationReport("test", str(legacy), str(backup))
    assert apply_baseline(legacy, backup, report=report)
    assert report.outcome == "COMMIT"
    assert report.steps[0]["from_version"] == 0
    assert report.steps[0]["to_version"] == 1
    assert report.backup_verified
    noop = MigrationReport("test", str(legacy), str(backup))
    assert not apply_baseline(legacy, backup, report=noop)
    assert noop.outcome == "NO_CHANGES"
    assert not noop.backup_verified


def test_report_preserves_committed_steps_on_later_failure(legacy, tmp_path, migration_root):
    from mta_project.maintenance.reporting import MigrationReport

    root, directory = migration_root
    (directory / "002_first.sql").write_text("CREATE TABLE example (x INTEGER);")
    (directory / "003_bad.sql").write_text("UPDATE inventory SET quantity = 0;")
    apply_baseline(legacy, tmp_path / "base.db", root=root)
    report = MigrationReport("test", str(legacy), str(tmp_path / "backup.db"))
    with pytest.raises(MigrationError):
        apply_pending(legacy, tmp_path / "backup.db", root=root, report=report)
    assert [step["outcome"] for step in report.steps] == ["COMMIT", "NOT_CONFIRMED"]
    assert report.outcome == "FAILED"
    assert inspect(legacy, root=root) == 2


def test_text_report_readable(historical, tmp_path):
    from mta_project.maintenance.reporting import MigrationReport

    backup = tmp_path / "backup.db"
    report = MigrationReport("test", str(historical), str(backup))
    assert apply_baseline(historical, backup, report=report)
    output = report.render()
    assert "BEFORE" in output and "AFTER" in output
    assert "Backup verification: VERIFIED" in output
    assert "Operational data (row counts)" in output
    assert "Revenue (stored price units)" in output
    assert "Revenue by device" in output
    assert "'MTA-001' / 'COLA'" in output
    assert "AUTOINCREMENT" in output
    assert "historical_data" in output
    assert output.endswith("RESULT: COMMIT")
    assert '"checksum"' not in output
    assert '"checksum"' in report.render("json")


def test_text_report_does_not_claim_failed_commit(historical, tmp_path, migration_root):
    from mta_project.maintenance.reporting import MigrationReport

    root, directory = migration_root
    (directory / "002_bad.sql").write_text("UPDATE sales SET price = 999;")
    apply_baseline(historical, tmp_path / "base.db", root=root)
    backup = tmp_path / "backup.db"
    report = MigrationReport("test", str(historical), str(backup))
    with pytest.raises(MigrationError):
        apply_pending(historical, backup, root=root, report=report)
    output = report.render()
    assert "Schema 1 -> 2: NOT_CONFIRMED" in output
    assert "UNCONFIRMED" in output
    assert "Error: MigrationError:" in output
    assert output.endswith("RESULT: FAILED")
    assert "RESULT: COMMIT" not in output


def test_packaged_conflict_migration_preserves_history(historical, tmp_path):
    from mta_project.maintenance.integrity import capture, differences

    apply_baseline(historical, tmp_path / "baseline.db")
    with closing(sqlite3.connect(historical)) as conn:
        before = capture(conn)
        ledger = conn.execute("SELECT * FROM schema_migrations").fetchall()
        sequences = conn.execute("SELECT * FROM sqlite_sequence ORDER BY name").fetchall()
    backup = tmp_path / "before-v2.db"
    assert plan(historical) == [2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert apply_pending(historical, backup) == [2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert inspect(backup) == 1
    assert inspect(historical) == 10
    with closing(sqlite3.connect(historical)) as conn:
        assert not differences(conn, before)
        after = capture(conn)
        assert after["event_conflicts"].count == 0
        assert after["event_conflict_history"].count == 0
        assert conn.execute("SELECT * FROM schema_migrations WHERE version=1").fetchall() == ledger
        assert conn.execute("SELECT * FROM sqlite_sequence ORDER BY name").fetchall() == sequences
    assert apply_pending(historical, tmp_path / "unused.db") == []
    assert not (tmp_path / "unused.db").exists()


@pytest.fixture
def conflict_db(historical, tmp_path):
    apply_baseline(historical, tmp_path / "baseline.db")
    migrate_to_six(historical, tmp_path / "before-v2.db")
    with closing(sqlite3.connect(historical)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        with conn:
            conn.execute(
                "INSERT INTO event_conflicts (device_id, conflict_type, event_id, "
                "original_event_id, original_payload, incoming_payload, conflict_hash, "
                "first_seen_at, last_seen_at) VALUES "
                "('MTA-001', 'EVENT_ID_CONFLICT', 'E1', 'E1', '{}', '{}', ?, "
                "'2026-12-06T09:00:00.000000Z', '2026-12-06T09:00:00.000000Z')",
                ("a" * 64,),
            )
            conn.execute(
                "INSERT INTO event_conflict_history "
                "(conflict_id, old_status, new_status, changed_at, changed_by) "
                "VALUES (1, NULL, 'OPEN', '2026-12-06T09:00:00.000000Z', 'SYSTEM')"
            )
        yield conn


@pytest.mark.parametrize("sql", [
    "UPDATE event_conflicts SET occurrence_count = 0",
    "UPDATE event_conflicts SET occurrence_count = 1.5",
    "UPDATE event_conflicts SET conflict_hash = 'invalid'",
    "UPDATE event_conflicts SET incoming_payload = '[]'",
    "UPDATE event_conflicts SET status = 'RESOLVED'",
    "UPDATE event_conflicts SET original_event_id = 'missing'",
    "UPDATE event_conflicts SET device_id = 'missing'",
    "UPDATE event_conflicts SET last_seen_at = '2020'",
    "UPDATE event_conflicts SET conflict_type = 'UNKNOWN'",
    "UPDATE event_conflict_history SET comment = 'edited'",
    "DELETE FROM event_conflict_history",
    "DELETE FROM event_conflicts",
    "INSERT INTO event_conflict_history VALUES (2,1,'OPEN','RESOLVED','2026','ENGINEER','note')",
])
def test_conflict_schema_rejects_invalid_changes(conflict_db, sql):
    with pytest.raises(sqlite3.IntegrityError), conflict_db:
        conflict_db.execute(sql)


def test_conflict_schema_allows_unaccepted_id_and_hash_collision(conflict_db):
    with conflict_db:
        conflict_db.execute(
            "INSERT INTO event_conflicts (device_id, conflict_type, event_id, "
            "original_event_id, original_payload, incoming_payload, conflict_hash, "
            "first_seen_at, last_seen_at) SELECT device_id, 'SESSION_CONFLICT', 'new-id', "
            "original_event_id, original_payload, incoming_payload, conflict_hash, "
            "first_seen_at, last_seen_at FROM event_conflicts WHERE conflict_id=1"
        )
    assert conflict_db.execute("SELECT COUNT(*) FROM event_conflicts").fetchone()[0] == 2


@pytest.mark.parametrize("recursive", [0, 1])
def test_conflict_history_replacement_refused(conflict_db, recursive):
    conflict_db.execute(f"PRAGMA recursive_triggers = {recursive}")
    before = conflict_db.execute("SELECT * FROM event_conflict_history").fetchall()
    with pytest.raises(sqlite3.IntegrityError), conflict_db:
        conflict_db.execute(
            "INSERT OR REPLACE INTO event_conflict_history "
            "VALUES (1,1,NULL,'OPEN','2026-12-06T09:00:00.000000Z','SYSTEM','changed')"
        )
    assert conflict_db.execute("SELECT * FROM event_conflict_history").fetchall() == before
    with conflict_db:
        conflict_db.execute(
            "INSERT INTO event_conflict_history "
            "(conflict_id,old_status,new_status,changed_at,changed_by) "
            "VALUES (1,'OPEN','UNDER_REVIEW','2026-12-06T10:00:00.000000Z','ENGINEER')"
        )
    assert conflict_db.execute("SELECT COUNT(*) FROM event_conflict_history").fetchone()[0] == 2


@pytest.mark.parametrize("empty_sales", [False, True])
def test_packaged_sale_session_scope_preserves_high_water(historical, tmp_path, empty_sales):
    from mta_project.maintenance.integrity import capture, differences

    with closing(sqlite3.connect(historical)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        assert _insert_sale(conn, "MTA-001", "OLD", "OLD", 130) == 130
        conn.execute("DELETE FROM sales WHERE sale_id=130")
        if empty_sales:
            conn.execute("DELETE FROM sales")
        before = capture(conn)
    apply_baseline(historical, tmp_path / "baseline.db")
    assert migrate_to_six(historical, tmp_path / "before.db") == [2, 3, 4, 5, 6]
    assert inspect(historical) == 6
    with closing(sqlite3.connect(historical)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        assert not differences(conn, before)
        assert conn.execute("SELECT seq FROM sqlite_sequence WHERE name='sales'").fetchone() == (130,)
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        conn.execute("INSERT INTO devices (device_id) VALUES ('MTA-002')")
        session = "S1"
        if empty_sales:
            assert _insert_sale(conn, "MTA-001", "NEW1", session) == 131
        expected = 132 if empty_sales else 131
        assert _insert_sale(conn, "MTA-002", "NEW2", session) == expected
        with pytest.raises(sqlite3.IntegrityError):
            _insert_sale(conn, "MTA-002", "DUP2", session)
        assert conn.execute(
            "SELECT COUNT(*) FROM sales WHERE session_id=?", (session,),
        ).fetchone() == (2,)


@pytest.fixture
def sequence_db(historical, tmp_path):
    apply_baseline(historical, tmp_path / "baseline.db")
    migrate_to_six(historical, tmp_path / "before.db")
    assert inspect(historical) == 6
    with closing(sqlite3.connect(historical)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        with conn:
            conn.execute("INSERT INTO devices (device_id) VALUES ('MTA-002')")
        yield conn


def _insert_sequence(conn, number, device="MTA-001", **changes):
    values = {
        "event_id": f"{device}-E{number:010d}" if isinstance(number, int) else "INVALID",
        "device_id": device, "event_type": "LOAD", "created_at": "2026-12-06T08:00:00Z",
        "data": "{}", "api_version": 2, "event_seq": number, "boot_id": "a" * 32,
        "boot_seq": 1, "uptime_ms": 0,
    }
    values.update(changes)
    conn.execute(
        f"INSERT INTO events ({', '.join(values)}) VALUES ({', '.join('?' for _ in values)})",
        tuple(values.values()),
    )


@pytest.mark.parametrize("number", [0, -1, 10000000000, 1.5])
def test_sequence_invalid_number(sequence_db, number):
    with pytest.raises(sqlite3.IntegrityError), sequence_db:
        _insert_sequence(sequence_db, number)


@pytest.mark.parametrize("changes", [
    {"api_version": 1},
    {"event_seq": None},
    {"boot_id": None},
    {"boot_id": "G" * 32},
    {"boot_seq": 0},
    {"boot_seq": 9007199254740992},
    {"uptime_ms": -1},
    {"uptime_ms": 9007199254740992},
    {"event_id": "WRONG"},
])
def test_sequence_invalid_metadata(sequence_db, changes):
    with pytest.raises(sqlite3.IntegrityError), sequence_db:
        _insert_sequence(sequence_db, 1, **changes)


def test_sequence_boundaries_and_scope(sequence_db):
    with sequence_db:
        _insert_sequence(sequence_db, 1)
        _insert_sequence(sequence_db, 9999999999)
        _insert_sequence(sequence_db, 1, "MTA-002")
    with pytest.raises(sqlite3.IntegrityError), sequence_db:
        _insert_sequence(sequence_db, 1)
    assert sequence_db.execute(
        "SELECT COUNT(*) FROM events WHERE event_seq IS NOT NULL"
    ).fetchone() == (3,)


def test_sequence_legacy_defaults(sequence_db):
    assert sequence_db.execute(
        "SELECT DISTINCT api_version, event_seq, boot_id, boot_seq, uptime_ms FROM events"
    ).fetchall() == [(1, None, None, None, None)]


def _insert_gap(conn, **changes):
    values = {
        "device_id": "MTA-001", "seq_from": 2, "seq_to": 9,
        "detected_at": "2026-12-06T08:00:00Z",
        "detected_by_event_id": "MTA-001-E0000000010", "status": "OPEN",
    }
    values.update(changes)
    conn.execute(
        f"INSERT INTO event_sequence_gaps ({', '.join(values)}) VALUES ({', '.join('?' for _ in values)})",
        tuple(values.values()),
    )


@pytest.mark.parametrize("changes", [
    {"seq_from": 0}, {"seq_from": 10}, {"seq_to": 10000000000},
    {"seq_from": 2.5}, {"status": "INVALID"}, {"device_id": "MTA-002"},
    {"detected_by_event_id": "missing"}, {"status": "RESOLVED"},
    {"closed_at": "2026-12-06T09:00:00Z"},
])
def test_sequence_gap_invalid(sequence_db, changes):
    with sequence_db:
        _insert_sequence(sequence_db, 10)
    with pytest.raises(sqlite3.IntegrityError), sequence_db:
        _insert_gap(sequence_db, **changes)


def test_sequence_gap_preservation(sequence_db):
    with sequence_db:
        _insert_sequence(sequence_db, 10)
        _insert_gap(sequence_db)
    for sql in (
        "UPDATE event_sequence_gaps SET seq_from=3",
        "DELETE FROM event_sequence_gaps",
        "INSERT OR REPLACE INTO event_sequence_gaps SELECT * FROM event_sequence_gaps",
    ):
        with pytest.raises(sqlite3.IntegrityError), sequence_db:
            sequence_db.execute(sql)
    with pytest.raises(sqlite3.IntegrityError), sequence_db:
        _insert_gap(sequence_db, seq_from=3)
    assert sequence_db.execute(
        "SELECT seq_from, seq_to, status FROM event_sequence_gaps"
    ).fetchall() == [(2, 9, "OPEN")]


def test_sequence_add_column_check_authorizer():
    from mta_project.maintenance.migrations import _execute_script

    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("CREATE TABLE events (event_id TEXT PRIMARY KEY)")
        conn.execute("INSERT INTO events VALUES ('legacy')")
        conn.commit()
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        _execute_script(
            conn,
            "ALTER TABLE events ADD COLUMN api_version INTEGER NOT NULL DEFAULT 1 "
            "CHECK (api_version IN (1, 2));",
        )
        assert conn.in_transaction
        assert conn.execute("SELECT api_version FROM events").fetchone() == (1,)
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            _execute_script(conn, "PRAGMA foreign_keys = OFF;")
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            _execute_script(conn, "PRAGMA writable_schema = ON;")
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            _execute_script(conn, "COMMIT;")
        assert conn.in_transaction
        conn.rollback()
        assert conn.execute("PRAGMA foreign_keys").fetchone() == (1,)
        assert conn.execute("PRAGMA writable_schema").fetchone() == (0,)
        assert conn.execute("SELECT * FROM events").fetchall() == [("legacy",)]
        assert [row[1] for row in conn.execute("PRAGMA table_info(events)")] == ["event_id"]


@pytest.mark.parametrize("status", ["OPEN", "PARTIAL", "RECOVERED", "VALID"])
def test_e77c_schema6_migration_preserves_history(historical, tmp_path, status):
    root = tmp_path / "schema5_resources"
    shutil.copytree(RESOURCE_ROOT, root)
    directory = root / "migrations" / "operational"
    for version in ("006", "007", "008", "009", "010"):
        for script in directory.glob(f"{version}_*.sql"):
            script.unlink()
    apply_baseline(historical, tmp_path / "baseline.db", root=root)
    assert apply_pending(historical, tmp_path / "before5.db", root=root) == [2, 3, 4, 5]
    assert inspect(historical) == 5
    with closing(sqlite3.connect(historical)) as conn, conn:
        _insert_sequence(conn, 1)
        _insert_sequence(conn, 10)
        _insert_gap(conn)
        if status in ("OPEN", "VALID"):
            _insert_sequence(conn, 2)
        if status in ("VALID", "PARTIAL"):
            conn.execute("UPDATE event_sequence_gaps SET status='PARTIAL'")
        elif status == "RECOVERED":
            conn.execute(
                "UPDATE event_sequence_gaps SET status='RECOVERED',closed_at='2026-12-06T09:00:00Z'"
            )

    def snapshot(path):
        with closing(sqlite3.connect(path)) as conn:
            return {
                table: conn.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
                for table in (
                    "events", "sales", "inventory", "device_errors", "event_sequence_gaps",
                    "event_conflicts", "event_conflict_history", "schema_migrations", "sqlite_sequence",
                )
            }

    before = snapshot(historical)
    backup = tmp_path / "before6.db"
    if status == "VALID":
        assert migrate_to_six(historical, backup) == [6]
        assert inspect(historical) == 6
        after = snapshot(historical)
        assert after.pop("schema_migrations")[:-1] == before["schema_migrations"]
        assert after == {key: value for key, value in before.items() if key != "schema_migrations"}
    else:
        with pytest.raises(MigrationError, match="Gap status contradicts event history"):
            migrate_to_six(historical, backup)
        assert inspect(historical) == 5
        assert snapshot(historical) == before
        with closing(sqlite3.connect(historical)) as conn:
            assert conn.execute(
                "SELECT COUNT(*) FROM sqlite_schema WHERE name='events_v2_update_guard'"
            ).fetchone() == (0,)
    assert inspect(backup) == 5
    assert snapshot(backup) == before


@pytest.fixture
def time_db(historical, tmp_path):
    apply_baseline(historical, tmp_path / "baseline.db")
    migrate_to_six(historical, tmp_path / "before6.db")
    with closing(sqlite3.connect(historical)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        _insert_sequence(conn, 1)
        _insert_sequence(conn, 10)
        _insert_gap(conn)
        conn.execute("UPDATE sqlite_sequence SET seq=100 WHERE name='sales'")
        conn.execute("UPDATE sqlite_sequence SET seq=200 WHERE name='device_errors'")
    return historical


def test_e82_preserve_time_history(time_db, tmp_path):
    from mta_project.maintenance.integrity import capture, differences

    with closing(sqlite3.connect(time_db)) as conn:
        before = capture(conn)
        counters = conn.execute("SELECT * FROM sqlite_sequence ORDER BY name").fetchall()
    backup = tmp_path / "before7.db"
    assert migrate_to_seven(time_db, backup) == [7]
    assert inspect(time_db) == 7
    assert inspect(backup) == 6
    with closing(sqlite3.connect(time_db)) as conn:
        assert not differences(conn, before)
        assert conn.execute("SELECT * FROM sqlite_sequence ORDER BY name").fetchall() == counters
        assert conn.execute("SELECT COUNT(*) FROM events WHERE device_time IS NOT created_at").fetchone() == (0,)
        assert conn.execute("SELECT COUNT(*) FROM events WHERE received_at IS NOT NULL").fetchone() == (0,)
        assert conn.execute("SELECT DISTINCT updated_at FROM inventory").fetchall() == [(None,)]
        assert conn.execute("SELECT status FROM device_errors").fetchall() == [("ACTIVE",)]
    with closing(sqlite3.connect(backup)) as conn:
        assert capture(conn) == before
    assert migrate_to_seven(time_db, tmp_path / "unused.db") == []


@pytest.mark.parametrize("occurred", [None, "2026-12-06T08:00:00Z"])
@pytest.mark.parametrize("cleared", [None, "2026-12-06T09:00:00Z"])
def test_e82_unknown_fault_times(time_db, tmp_path, occurred, cleared):
    migrate_to_seven(time_db, tmp_path / "before7.db")
    with closing(sqlite3.connect(time_db)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        _insert_sequence(conn, 11, event_type="ERROR_SET", created_at=occurred, device_time=occurred)
        _insert_sequence(conn, 12, event_type="ERROR_CLEAR", created_at=cleared, device_time=cleared)
        conn.execute(
            "INSERT INTO device_errors (device_id,error_code,occurred_at,cleared_at,set_event_id,clear_event_id,status) "
            "VALUES ('MTA-001','NEW',?,?,'MTA-001-E0000000011','MTA-001-E0000000012','CLEARED')",
            (occurred, cleared),
        )
        _insert_sequence(conn, 13, event_type="ERROR_SET", created_at=None, device_time=None)
        conn.execute(
            "INSERT INTO device_errors (device_id,error_code,set_event_id) "
            "VALUES ('MTA-001','NEW','MTA-001-E0000000013')"
        )
        assert conn.execute("SELECT status FROM device_errors WHERE error_code='NEW' ORDER BY error_id").fetchall() == [
            ("CLEARED",), ("ACTIVE",),
        ]


def test_e82_unknown_sale(time_db, tmp_path):
    migrate_to_seven(time_db, tmp_path / "before7.db")
    with closing(sqlite3.connect(time_db)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        _insert_sequence(conn, 11, event_type="SALE", created_at=None, device_time=None, session_id="NEW")
        conn.execute(
            "INSERT INTO sales (session_id,device_id,product_id,price,payment,dispense,event_id) "
            "VALUES ('NEW','MTA-001','COLA',100,'SUCCESS','SUCCESS','MTA-001-E0000000011')"
        )
        assert conn.execute("SELECT sold_at FROM sales WHERE session_id='NEW'").fetchone() == (None,)
        assert conn.execute("SELECT SUM(price) FROM sales").fetchone() == (400,)


@pytest.mark.parametrize("sql", [
    "UPDATE events SET received_at='changed' WHERE api_version=2",
    "DELETE FROM events WHERE api_version=2",
    "INSERT OR REPLACE INTO events SELECT * FROM events WHERE event_seq=10",
    "UPDATE event_sequence_gaps SET seq_from=3",
    "DELETE FROM event_sequence_gaps",
    "UPDATE event_sequence_gaps SET status='RECOVERED',closed_at='2026-12-06T09:00:00Z'",
    "UPDATE device_errors SET status='CLEARED'",
    "UPDATE device_errors SET cleared_at='2026-12-06T09:00:00Z'",
])
def test_e82_guards(time_db, tmp_path, sql):
    migrate_to_seven(time_db, tmp_path / "before7.db")
    with closing(sqlite3.connect(time_db)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        with pytest.raises(sqlite3.IntegrityError), conn:
            conn.execute(sql)


def test_e82_backfill_failure_rolls_back(time_db, tmp_path, monkeypatch):
    from mta_project.maintenance import migrations
    from mta_project.maintenance.integrity import capture

    with closing(sqlite3.connect(time_db)) as conn:
        before = capture(conn)

    def fail(conn):
        raise MigrationError("Injected time backfill failure")

    monkeypatch.setattr(migrations, "_validate_time_backfill", fail)
    backup = tmp_path / "before7.db"
    with pytest.raises(MigrationError, match="Injected time backfill failure"):
        migrate_to_seven(time_db, backup)
    assert inspect(time_db) == inspect(backup) == 6
    for path in (time_db, backup):
        with closing(sqlite3.connect(path)) as conn:
            assert capture(conn) == before


@pytest.mark.parametrize("status", ["OPEN", "PARTIAL", "RECOVERED", "RESOLVED"])
def test_e824_populated_history(time_db, tmp_path, status):
    from mta_project.maintenance.integrity import capture, differences

    with closing(sqlite3.connect(time_db)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            "INSERT INTO events (event_id,device_id,event_type,created_at,data) "
            "VALUES ('F2','MTA-001','ERROR_CLEAR','2026-12-06T09:00:00Z','{}')"
        )
        conn.execute(
            "UPDATE device_errors SET cleared_at='2026-12-06T09:00:00Z',clear_event_id='F2'"
        )
        conn.execute(
            "INSERT INTO event_conflicts (device_id,conflict_type,event_id,original_event_id,"
            "original_payload,incoming_payload,conflict_hash,first_seen_at,last_seen_at) "
            "VALUES ('MTA-001','EVENT_ID_CONFLICT','E1','E1','{}','{}',?,"
            "'2026-12-06T09:00:00Z','2026-12-06T09:00:00Z')",
            ("a" * 64,),
        )
        conn.execute(
            "INSERT INTO event_conflict_history (conflict_id,new_status,changed_at,changed_by) "
            "VALUES (1,'OPEN','2026-12-06T09:00:00Z','SYSTEM')"
        )
        if status == "PARTIAL":
            _insert_sequence(conn, 2)
            conn.execute("UPDATE event_sequence_gaps SET status='PARTIAL'")
        elif status == "RECOVERED":
            for number in range(2, 10):
                _insert_sequence(conn, number)
            conn.execute(
                "UPDATE event_sequence_gaps SET status='RECOVERED',closed_at='2026-12-06T09:00:00Z'"
            )
        elif status == "RESOLVED":
            conn.execute(
                "UPDATE event_sequence_gaps SET status='RESOLVED',closed_at='2026-12-06T09:00:00Z',"
                "closed_by='ENGINEER',resolution_note='Reviewed history'"
            )
        before = capture(conn)
        triggers = conn.execute(
            "SELECT name,sql FROM sqlite_schema WHERE type='trigger' ORDER BY name"
        ).fetchall()
    backup = tmp_path / "before7.db"
    assert migrate_to_seven(time_db, backup) == [7]
    assert inspect(time_db) == 7
    with closing(sqlite3.connect(time_db)) as conn:
        assert not differences(conn, before)
        assert conn.execute("SELECT status FROM device_errors").fetchall() == [("CLEARED",)]
        assert conn.execute("SELECT status FROM event_sequence_gaps").fetchall() == [(status,)]
        assert conn.execute(
            "SELECT name,sql FROM sqlite_schema WHERE type='trigger' ORDER BY name"
        ).fetchall() == triggers
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    with closing(sqlite3.connect(backup)) as conn:
        assert capture(conn) == before


def test_e824_empty_high_water(time_db, tmp_path):
    with closing(sqlite3.connect(time_db)) as conn, conn:
        conn.execute("DELETE FROM sales")
        conn.execute("DELETE FROM device_errors")
    assert migrate_to_seven(time_db, tmp_path / "before7.db") == [7]
    with closing(sqlite3.connect(time_db)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        assert conn.execute("SELECT * FROM sqlite_sequence ORDER BY name").fetchall() == [
            ("device_errors", 200), ("sales", 100),
        ]
        conn.execute(
            "INSERT INTO sales (session_id,device_id,product_id,price,payment,dispense,sold_at,event_id) "
            "VALUES ('S1','MTA-001','COLA',100,'SUCCESS','SUCCESS','2026-12-05T10:00:00Z','E1')"
        )
        conn.execute(
            "INSERT INTO device_errors (device_id,error_code,occurred_at,set_event_id) "
            "VALUES ('MTA-001','TEST','2026-12-05T10:00:00Z','F1')"
        )
        assert conn.execute("SELECT sale_id FROM sales").fetchone() == (101,)
        assert conn.execute("SELECT error_id FROM device_errors").fetchone() == (201,)


@pytest.mark.parametrize("phase", ["rebuild", "commit"])
def test_e824_failure_rolls_back(time_db, tmp_path, monkeypatch, phase):
    from mta_project.maintenance import migrations
    from mta_project.maintenance.integrity import capture

    def snapshot(path):
        with closing(sqlite3.connect(path)) as conn:
            return (
                capture(conn),
                conn.execute("SELECT * FROM schema_migrations ORDER BY version").fetchall(),
                conn.execute("SELECT * FROM sqlite_sequence ORDER BY name").fetchall(),
            )

    before = snapshot(time_db)
    original = migrations._apply_one

    def apply(conn, migration, *args):
        if phase == "rebuild":
            prefix = migration.sql.split("ALTER TABLE events_new RENAME TO events;", 1)[0]
            migrations._execute_script(conn, prefix)
            raise sqlite3.OperationalError("Injected rebuild failure")
        original(conn, migration, *args)

        def authorizer(action, arg1, arg2, database, trigger):
            if action == sqlite3.SQLITE_TRANSACTION and arg1 == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(authorizer)

    monkeypatch.setattr(migrations, "_apply_one", apply)
    backup = tmp_path / "failed7.db"
    with pytest.raises(sqlite3.DatabaseError):
        migrate_to_seven(time_db, backup)
    assert inspect(time_db) == inspect(backup) == 6
    assert snapshot(time_db) == snapshot(backup) == before
    monkeypatch.setattr(migrations, "_apply_one", original)
    assert migrate_to_seven(time_db, tmp_path / "retry7.db") == [7]
    assert inspect(time_db) == 7
    after = snapshot(time_db)
    assert migrate_to_seven(time_db, tmp_path / "unused7.db") == []
    assert snapshot(time_db) == after
    assert not (tmp_path / "unused7.db").exists()


@pytest.mark.parametrize("empty", [False, True])
def test_e856_migration_preserves_faults(time_db, tmp_path, empty):
    from mta_project.maintenance.integrity import capture

    assert migrate_to_seven(time_db, tmp_path / "before7.db") == [7]
    with closing(sqlite3.connect(time_db)) as conn, conn:
        if empty:
            conn.execute("DELETE FROM device_errors")
        else:
            conn.execute("UPDATE device_errors SET occurred_at='2026-12-06T12:00:00+03:00'")
        before = capture(conn)
        counters = conn.execute("SELECT * FROM sqlite_sequence ORDER BY name").fetchall()
        triggers = conn.execute(
            "SELECT name,sql FROM sqlite_schema WHERE type='trigger' ORDER BY name"
        ).fetchall()
    backup = tmp_path / "before8.db"
    assert migrate_to_eight(time_db, backup) == [8]
    assert inspect(time_db) == 8
    assert inspect(backup) == 7
    for db in (time_db, backup):
        with closing(sqlite3.connect(db)) as conn:
            assert capture(conn) == before
            assert conn.execute("SELECT * FROM sqlite_sequence ORDER BY name").fetchall() == counters
            assert conn.execute(
                "SELECT name,sql FROM sqlite_schema WHERE type='trigger' ORDER BY name"
            ).fetchall() == triggers
    assert migrate_to_eight(time_db, tmp_path / "unused8.db") == []


@pytest.mark.parametrize("phase", ["chronology", "rebuild", "commit"])
def test_e856_migration_failure(time_db, tmp_path, monkeypatch, phase):
    from mta_project.maintenance import migrations
    from mta_project.maintenance.integrity import capture

    assert migrate_to_seven(time_db, tmp_path / "before7.db") == [7]

    def snapshot(db):
        with closing(sqlite3.connect(db)) as conn:
            return (
                capture(conn),
                conn.execute("SELECT * FROM schema_migrations ORDER BY version").fetchall(),
                conn.execute("SELECT * FROM sqlite_sequence ORDER BY name").fetchall(),
            )

    if phase == "chronology":
        with closing(sqlite3.connect(time_db)) as conn, conn:
            conn.execute("UPDATE device_errors SET occurred_at='invalid'")
    before = snapshot(time_db)
    original = migrations._apply_one

    def apply(conn, migration, *args):
        if phase == "rebuild":
            prefix = migration.sql.split("ALTER TABLE device_errors_new RENAME TO device_errors;", 1)[0]
            migrations._execute_script(conn, prefix)
            raise sqlite3.OperationalError("Injected rebuild failure")
        original(conn, migration, *args)
        if phase == "commit":
            def authorizer(action, arg1, arg2, database, trigger):
                if action == sqlite3.SQLITE_TRANSACTION and arg1 == "COMMIT":
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            conn.set_authorizer(authorizer)

    monkeypatch.setattr(migrations, "_apply_one", apply)
    backup = tmp_path / "failed8.db"
    expected = MigrationError if phase == "chronology" else sqlite3.DatabaseError
    with pytest.raises(expected):
        migrate_to_eight(time_db, backup)
    assert inspect(time_db) == inspect(backup) == 7
    assert snapshot(time_db) == snapshot(backup) == before
