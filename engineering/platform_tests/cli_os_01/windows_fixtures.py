"""Create and inspect disposable Windows schema-10 fixtures only."""
import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(r"C:\MTA-CLI-OS-01\data")


def seed(path):
    from mta_project.maintenance import migrations
    if path.exists():
        raise RuntimeError("Fixture already exists")
    with closing(sqlite3.connect(path)) as conn, conn:
        for name in migrations.BASELINE_FILES:
            conn.executescript((migrations.RESOURCE_ROOT / name).read_text(encoding="utf-8"))
        conn.execute("INSERT INTO devices(device_id) VALUES ('MTA-001')")
        conn.execute("INSERT INTO products(product_id) VALUES ('COLA')")
        conn.execute("INSERT INTO inventory VALUES ('MTA-001','COLA',7)")
    migrations.apply_baseline(path, path.with_suffix(".baseline"))
    migrations.apply_pending(path, path.with_suffix(".before"))
    if migrations.inspect(path) != 10:
        raise RuntimeError("Wrong fixture schema")
    path.with_name(path.name + ".maintenance.lock").touch(exist_ok=True)


def snapshot(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        result = {}
        for (name,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
            quoted = '"' + name.replace('"', '""') + '"'
            result[name] = sorted(conn.execute("SELECT * FROM " + quoted).fetchall(), key=repr)
        result["__schema__"] = conn.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name").fetchall()
        return result


if __name__ == "__main__":
    if sys.platform != "win32" or not ROOT.is_dir():
        raise SystemExit("Windows fixture required")
    if sys.argv[1:] == ["seed"]:
        for name in ("test.db", "dev.db"):
            seed(ROOT / name)
    elif sys.argv[1:] == ["snapshot"]:
        data = {}
        for name in ("test.db", "dev.db"):
            rows = snapshot(ROOT / name)
            data[name] = {
                "digest": hashlib.sha256(json.dumps(rows, sort_keys=True, default=repr).encode()).hexdigest(),
                "tables": rows,
            }
        print(json.dumps(data, sort_keys=True, default=repr))
    else:
        raise SystemExit("Unknown fixture command")
