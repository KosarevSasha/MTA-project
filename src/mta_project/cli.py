"""Engineering stock-correction CLI; no HTTP or hardware operations."""
import argparse
import json
import logging
import sqlite3
import sys
import uuid
from dataclasses import asdict

from mta_project.authorization import AuthorizationError
from mta_project.database_binding import authorize_target
from mta_project.maintenance.locking import maintenance_lock
from mta_project.services import stock_correction as sc

logger = logging.getLogger(__name__)

EXIT_CODES = {
    "preview": 0, "applied": 0, "already_applied": 0, "found": 0,
    "stale_inventory": 1, "correction_conflict": 1, "no_change": 1,
    "inventory_not_found": 1, "correction_not_found": 1, "invalid_reference": 1,
    "invalid_parameters": 2, "access_denied": 3, "storage_error": 4,
    "cancelled": 5,
}
ADVICE = {
    "preview": "Read only; no reservation.",
    "applied": "Verify HISTORY and PREVIEW before returning to service.",
    "already_applied": "Verify original HISTORY and current PREVIEW.",
    "found": "Original correction record.",
    "stale_inventory": "Repeat PREVIEW and reassess; do not silently change expectations.",
    "correction_conflict": "Check UUID and original parameters including author.",
    "no_change": "No correction required.",
    "inventory_not_found": "Check device and product.",
    "correction_not_found": "Check UUID and environment.",
    "invalid_reference": "Check related records.",
    "invalid_parameters": "Correct request parameters.",
    "access_denied": "Check authorization and trusted configuration.",
    "storage_error": "Result may be uncertain. Verify original target and history; retry only the exact original request with the same UUID and author if appropriate.",
    "cancelled": "Operation cancelled before service execution.",
}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Do not echo arbitrary untrusted argument values.
        self.print_usage(sys.stderr)
        self.exit(2, "Invalid command arguments.\n")


def parser() -> argparse.ArgumentParser:
    root = Parser(prog="mta-cli", allow_abbrev=False)
    groups = root.add_subparsers(dest="group", required=True)
    stock = groups.add_parser("stock-correction", allow_abbrev=False)
    actions = stock.add_subparsers(dest="action", required=True)
    for action in ("preview", "apply", "history"):
        command = actions.add_parser(action, allow_abbrev=False)
        command.add_argument("--environment", required=True, choices=("DEV", "TEST", "PROD"))
        command.add_argument("--format", choices=("text", "json"), default="text")
        if action != "history":
            command.add_argument("--device-id", required=True)
            command.add_argument("--product-id", required=True)
        if action == "history":
            command.add_argument("--correction-id", required=True)
        if action == "apply":
            for name in ("expected-quantity", "expected-revision", "new-quantity"):
                command.add_argument("--" + name, type=int, required=True)
            command.add_argument("--reason-code", required=True)
            command.add_argument("--reason", required=True)
            command.add_argument("--correction-id")
            command.add_argument("--related-conflict-id", type=int)
            command.add_argument("--related-gap-id", type=int)
            command.add_argument("--notes")
            command.add_argument("--yes", action="store_true")
    return root


def _request(args: argparse.Namespace) -> sc.CorrectionRequest:
    cid = args.correction_id
    if cid is None:
        if args.yes:
            raise ValueError("Explicit UUID required")
        cid = str(uuid.uuid4())
    if not sc.UUID4.fullmatch(cid):
        raise ValueError("Invalid UUID")
    return sc.CorrectionRequest(
        cid, args.device_id, args.product_id, args.expected_quantity,
        args.expected_revision, args.new_quantity, args.reason_code,
        args.reason, args.related_conflict_id, args.related_gap_id, args.notes,
    )


def _confirm(args: argparse.Namespace, request: sc.CorrectionRequest,
             target: sc.AuthorizedTarget) -> bool:
    data = {
        "environment": target.environment, "database_path": str(target.path),
        "database_identity": target.expected_identity,
        "operator_id": target.operator_id, **asdict(request),
    }
    # ASCII JSON preserves Unicode and escapes terminal control characters.
    print(json.dumps(data, ensure_ascii=True), file=sys.stderr, flush=True)
    if args.yes:
        return True
    if not sys.stdin.isatty():
        return False
    print("Confirm correction [y/N]: ", end="", file=sys.stderr, flush=True)
    return sys.stdin.readline().strip() == "y"


def execute(args: argparse.Namespace) -> sc.CorrectionResult:
    action = args.action
    permission = "stock_correction." + action
    device = getattr(args, "device_id", None)
    entered_service = False
    try:
        initial = authorize_target(permission, args.environment, device)
        logger.info("Preliminary authorization granted")
        request = None
        if action == "apply":
            try:
                request = _request(args)
            except ValueError:
                return sc.CorrectionResult("invalid_parameters")
            if not _confirm(args, request, initial):
                logger.info("Correction cancelled")
                return sc.CorrectionResult("cancelled")
            logger.info("Correction confirmed")

        with maintenance_lock(initial.path):
            # Fresh authorization inside the maintenance lock, immediately before
            # entering the service. Compare the whole frozen target.
            def authorize(service_action: str) -> sc.AuthorizedTarget | None:
                if service_action != action:
                    return None
                fresh = authorize_target(permission, args.environment, device)
                if fresh != initial:
                    return None
                return fresh

            entered_service = True
            if action == "apply":
                assert request is not None
                return sc.apply_correction(authorize, request)
            if action == "preview":
                return sc.preview_correction(authorize, args.device_id, args.product_id)
            result = sc.get_correction(authorize, args.correction_id)
            if result.record is not None:
                # The actual record device defines the history scope.
                fresh = authorize_target(permission, args.environment, result.record.device_id)
                if fresh != initial:
                    return sc.CorrectionResult("access_denied")
            return result
    except AuthorizationError:
        logger.warning("Authorization denied")
        return sc.CorrectionResult("access_denied")
    except KeyboardInterrupt:
        return sc.CorrectionResult("storage_error" if entered_service else "cancelled")
    except (OSError, sqlite3.Error, RuntimeError, ValueError):
        # Avoid paths, configuration contents and arbitrary exception text.
        logger.error("Engineering operation failed")
        return sc.CorrectionResult("storage_error")


def emit(args: argparse.Namespace, result: sc.CorrectionResult) -> int:
    status = result.status if result.status in EXIT_CODES else "storage_error"
    data = {"status": status, "environment": args.environment, "message": ADVICE[status]}
    if result.inventory is not None and status == "preview":
        data.update(asdict(result.inventory))
    if result.record is not None and status in {"applied", "already_applied", "found"}:
        data.update(asdict(result.record))
        data["delta"] = result.record.delta
    if args.format == "json":
        print(json.dumps(data, ensure_ascii=True), flush=True)
    else:
        for key, value in data.items():
            print(f"{key}: {json.dumps(value, ensure_ascii=True)}")
        sys.stdout.flush()
    return EXIT_CODES[status]


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(levelname)s: %(message)s")
    logger.info("Engineering operation started: %s", args.action)
    result = execute(args)
    logger.info("Engineering operation status: %s", result.status)
    try:
        return emit(args, result)
    except (OSError, KeyboardInterrupt):
        return 4


if __name__ == "__main__":
    sys.exit(main())
