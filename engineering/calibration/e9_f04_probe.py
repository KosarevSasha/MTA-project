"""Read-only source checkout, disposable full SQL schema reproduction."""
import sqlite3
from pathlib import Path

root = Path("candidate/src/mta_project/maintenance/sql_resources")
now = "2026-12-08T10:00:00.000000Z"
with sqlite3.connect(":memory:") as db:
    for name in ("mta_schema.sql", "mta_errors.sql"):
        db.executescript((root / name).read_text(encoding="utf-8"))
    for path in sorted((root / "migrations/operational").glob("*.sql")):
        if path.name.endswith(".schema.sql"):
            continue
        db.execute("PRAGMA foreign_keys=OFF")
        db.executescript(path.read_text(encoding="utf-8"))
    db.execute("PRAGMA foreign_keys=ON")
    assert db.execute("PRAGMA foreign_keys").fetchone() == (1,)
    db.execute("INSERT INTO devices(device_id) VALUES ('D')")
    db.execute("INSERT INTO products(product_id) VALUES ('P')")
    db.execute("INSERT INTO inventory(device_id,product_id,quantity) VALUES ('D','P',7)")
    columns = ("correction_id,device_id,product_id,old_quantity,new_quantity,"
               "old_revision,new_revision,reason_code,reason,operator_id,applied_at")
    a = ("00000000-0000-4000-8000-000000000001","D","P",7,6,0,1,"OTHER","original","engineer",now)
    b = ("00000000-0000-4000-8000-000000000002","D","P",7,5,0,1,"OTHER","replacement","engineer",now)
    db.execute(f"INSERT INTO stock_corrections({columns}) VALUES (?,?,?,?,?,?,?,?,?,?,?)", a)
    db.commit()
    assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    print("SQLITE_VERSION", sqlite3.sqlite_version, flush=True)
    print("CONFLICT_INDEXES", db.execute("PRAGMA index_list(event_conflicts)").fetchall(), flush=True)
    rowid = db.execute("SELECT rowid FROM stock_corrections").fetchone()[0]
    for recursive in (0,1):
        db.execute(f"PRAGMA recursive_triggers={recursive}")
        for alias in ("rowid","_rowid_","oid"):
            db.execute("SAVEPOINT probe")
            try:
                db.execute(f"INSERT OR REPLACE INTO stock_corrections({alias},{columns}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",(rowid,*b))
                rows = db.execute("SELECT correction_id,reason FROM stock_corrections").fetchall()
                assert rows == [(b[0],b[8])]
                print("REPLACED", recursive, alias, rows, flush=True)
            except sqlite3.IntegrityError as e:
                assert db.execute("SELECT correction_id,reason FROM stock_corrections").fetchall() == [(a[0],a[8])]
                print("BLOCKED", recursive, alias, str(e), flush=True)
            finally:
                db.execute("ROLLBACK TO probe")
                db.execute("RELEASE probe")
    print("E9_F04_PROBE_COMPLETE",flush=True)
