"""Opt-in DEV benchmark; creates only disposable synthetic databases."""

import argparse
import gc
import json
import platform
import shutil
import sqlite3
import tempfile
import time
import tracemalloc
from contextlib import closing
from pathlib import Path

from mta_project.maintenance import migrations
from mta_project.maintenance.integrity import capture
from mta_project.maintenance.reporting import MigrationReport

PROFILES = {
    "small": (1, 1000),
    "medium": (10, 10000),
    "large": (50, 100000),
    "stress": (100, 1000000),
}
STAMP = "2026-01-01T00:00:00Z"


def generate(path: Path, devices: int, sales: int):
    with closing(sqlite3.connect(path)) as conn:
        for name in migrations.BASELINE_FILES:
            conn.executescript(
                (migrations.RESOURCE_ROOT / name).read_text(encoding="utf-8")
            )
        with conn:
            conn.executemany("INSERT INTO devices (device_id) VALUES (?)",
                             ((f"MTA-{i:03}",) for i in range(devices)))
            conn.execute("INSERT INTO products (product_id) VALUES ('COLA')")
            conn.executemany("INSERT INTO inventory VALUES (?, 'COLA', 7)",
                             ((f"MTA-{i:03}",) for i in range(devices)))
            for first in range(0, sales, 1000):
                events = []
                purchases = []
                for i in range(first, min(first + 1000, sales)):
                    device = f"MTA-{i % devices:03}"
                    session = f"S-{i}"
                    event = f"E-{i}-0"
                    for j in range(5):
                        events.append((f"E-{i}-{j}", device,
                                       "SALE" if j == 0 else "LOAD", session if j == 0 else None,
                                       STAMP, '{"product_id":"COLA","quantity":1}'))
                    purchases.append((session, device, STAMP, event))
                conn.executemany("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)", events)
                conn.executemany(
                    "INSERT INTO sales (session_id, device_id, product_id, price, "
                    "payment, dispense, sold_at, event_id) "
                    "VALUES (?, ?, 'COLA', 100, 'SUCCESS', 'SUCCESS', ?, ?)",
                    purchases,
                )


def measure(label, operation, *, trace_memory=False):
    gc.collect()
    if trace_memory:
        tracemalloc.start()
    start = time.perf_counter()
    try:
        result = operation()
        elapsed = time.perf_counter() - start
        peak = tracemalloc.get_traced_memory()[1] if trace_memory else None
    finally:
        if trace_memory:
            tracemalloc.stop()
    print(f"{label}: {elapsed:.3f} s", flush=True)
    return result, {"seconds": round(elapsed, 6), "python_peak_bytes": peak}


def run(profile, *, trace_memory=False):
    devices, sales = PROFILES[profile]
    with tempfile.TemporaryDirectory(prefix="mta-a08-") as directory:
        root = Path(directory)
        free = shutil.disk_usage(root).free
        # Conservative initial disk allowance; not an exact size prediction.
        if free < max(512 * 1024**2, sales * 10000):
            raise RuntimeError("Insufficient free disk space for selected profile")
        scripts = root / "scripts"
        migration_dir = scripts / "migrations" / "operational"
        migration_dir.mkdir(parents=True)
        for name in migrations.BASELINE_FILES:
            shutil.copyfile(migrations.RESOURCE_ROOT / name, scripts / name)
        sql = "ALTER TABLE events ADD COLUMN benchmark_received_at TEXT;"
        for name in ("002_benchmark.sql", "002_benchmark.schema.sql"):
            (migration_dir / name).write_text(sql, encoding="utf-8")
        path = root / "source.db"
        metrics = {}

        def timed(label, operation):
            result, metric = measure(label, operation, trace_memory=trace_memory)
            metrics[label] = metric
            return result

        timed("generate", lambda: generate(path, devices, sales))
        size = path.stat().st_size
        assert timed("inspect_legacy", lambda: migrations.inspect(path, root=scripts)) == 0
        with closing(sqlite3.connect(path)) as conn:
            timed("integrity_and_fk", lambda: migrations._integrity(conn))
            before = timed("capture", lambda: capture(conn))
        assert before["sales"].count == sales
        assert before["events"].count == sales * 5
        plain = root / "plain.db"
        shutil.copyfile(path, plain)
        timed("baseline", lambda: migrations.apply_baseline(path, root / "base.db", root=scripts))
        timed("baseline_plain_copy", lambda: migrations.apply_baseline(
            plain, root / "plain-base.db", root=scripts
        ))
        backup = root / "migration-backup.db"
        report = MigrationReport(migrations.SERVER_VERSION, str(path), str(backup))
        assert timed("migration_with_report", lambda: migrations.apply_pending(
            path, backup, root=scripts, report=report
        )) == [2]
        assert timed("migration_without_report", lambda: migrations.apply_pending(
            plain, root / "plain-backup.db", root=scripts
        )) == [2]
        timed("render_text", report.render)
        timed("render_json", lambda: report.render("json"))
        assert timed("inspect_migrated", lambda: migrations.inspect(path, root=scripts)) == 2
        assert migrations.inspect(backup, root=scripts) == 1
        assert report.outcome == "COMMIT" and report.backup_verified
        with closing(sqlite3.connect(path)) as conn:
            assert not migrations.differences(conn, before)
        return {
            "profile": profile, "devices": devices, "sales": sales, "events": sales * 5,
            "database_bytes": size, "backup_bytes": backup.stat().st_size,
            "platform": platform.platform(), "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version, "trace_memory": trace_memory,
            "metrics": metrics, "result": "PASS",
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=tuple(PROFILES), default="small")
    parser.add_argument("--trace-memory", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run(args.profile, trace_memory=args.trace_memory), indent=2))


if __name__ == "__main__":
    main()
