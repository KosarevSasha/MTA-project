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
        data = asdict(self)
        if output_format == "json":
            return json.dumps(data, ensure_ascii=False, indent=2)
        lines = [
            f"MTA migration report | {self.started_at} | {self.server_version}",
            f"Database: {self.database}",
            f"Backup: {self.backup} | verified={self.backup_verified}",
            f"Outcome: {self.outcome}",
        ]
        for step in self.steps:
            lines.append(
                f"Schema {step['from_version']} -> {step['to_version']}: "
                f"{step['outcome']}"
            )
            for phase in ("before", "after"):
                if step.get(phase) is not None:
                    lines.append(f"  {phase}: {json.dumps(step[phase], ensure_ascii=False)}")
            if step.get("checks"):
                lines.append(f"  checks: {json.dumps(step['checks'])}")
        if self.error:
            lines.append(f"Error: {self.error}")
        return "\n".join(lines)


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
