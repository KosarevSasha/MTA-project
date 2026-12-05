"""Read-only engineering summaries of verified migration snapshots."""

import json
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

from mta_project.maintenance.integrity import TableSnapshot, capture


@dataclass
class MigrationReport:
    server_version: str
    database: str
    backup: str
    started_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    backup_verified: bool = False
    steps: list[dict] = field(default_factory=list)
    outcome: str = "IN_PROGRESS"
    error: str | None = None

    def render(self, output_format: str = "text") -> str:
        if output_format == "json":
            return json.dumps(asdict(self), ensure_ascii=False, indent=2)
        lines = [
            "MTA MIGRATION REPORT",
            f"Started (UTC): {self.started_at}",
            f"Server: {self.server_version}",
            f"Database: {self.database}",
            f"Backup: {self.backup}",
            "Backup verification: " + ("VERIFIED" if self.backup_verified else "NOT CONFIRMED"),
        ]
        for step in self.steps:
            lines.extend([
                "",
                (
                    f"Schema {step['from_version']} -> {step['to_version']}: "
                    f"{step['outcome']}"
                ),
            ])
            lines.extend(_render_step(step))
        if not self.steps:
            lines.extend(["", "No migration steps recorded."])
        if self.error:
            lines.extend(["", f"Error: {self.error}"])
        lines.extend(["", f"RESULT: {self.outcome}"])
        return "\n".join(lines)


def _comparison(title: str, before: dict, after: dict | None) -> list[str]:
    lines = ["", title]
    keys = sorted(set(before) | set(after or {}))
    if not keys:
        lines.append("  (no entries)" if after is not None else "  (no before entries; after unconfirmed)")
        return lines
    width = max(24, *(len(str(key)) for key in keys))
    lines.append(f"  {'Item':<{width}} {'BEFORE':>14} {'AFTER':>14}")
    lines.append("  " + "-" * (width + 30))
    for key in keys:
        left = str(before.get(key, "-"))
        right = "UNCONFIRMED" if after is None else str(after.get(key, "-"))
        lines.append(f"  {key!s:<{width}} {left:>14} {right:>14}")
    return lines


def _inventory(snapshot_data: dict) -> dict:
    return {
        f"{row['device_id']!r} / {row['product_id']!r}": row["quantity"]
        for row in snapshot_data["inventory"]
    }


def _counts(snapshot_data: dict) -> dict:
    return {name: table["count"] for name, table in snapshot_data["tables"].items()}


def _render_step(step: dict) -> list[str]:
    before = step["before"]
    after = step.get("after")
    lines = _comparison("Operational data (row counts)", _counts(before),
                        None if after is None else _counts(after))
    lines.extend(_comparison(
        "Revenue (stored price units)", {"Total": before["revenue_total"]},
        None if after is None else {"Total": after["revenue_total"]},
    ))
    lines.extend(_comparison(
        "Revenue by device", before["revenue_by_device"],
        None if after is None else after["revenue_by_device"],
    ))
    lines.extend(_comparison(
        "Inventory (device / product)", _inventory(before),
        None if after is None else _inventory(after),
    ))
    lines.extend(_comparison(
        "AUTOINCREMENT", before["autoincrement"],
        None if after is None else after["autoincrement"],
    ))
    lines.extend(["", "Verification"])
    if step.get("checks"):
        lines.extend(f"  {name:<24} {value}" for name, value in step["checks"].items())
    else:
        lines.append("  NOT CONFIRMED")
    return lines


def snapshot(conn: sqlite3.Connection, sequences: dict[str, int],
             tables: dict[str, TableSnapshot] | None = None) -> dict:
    # Amounts use the stored price unit. Python integers avoid SQLite SUM overflow.
    revenues: dict[str, int] = {}
    for device, price in conn.execute("SELECT device_id, price FROM main.sales"):
        revenues[device] = revenues.get(device, 0) + price
    return {
        "tables": {name: asdict(value) for name, value in (
            capture(conn) if tables is None else tables
        ).items()},
        "revenue_total": sum(revenues.values()),
        "revenue_by_device": revenues,
        "inventory": [
            {"device_id": device, "product_id": product, "quantity": quantity}
            for device, product, quantity in conn.execute(
                "SELECT device_id, product_id, quantity FROM main.inventory "
                "ORDER BY device_id, product_id"
            )
        ],
        "autoincrement": sequences,
    }
