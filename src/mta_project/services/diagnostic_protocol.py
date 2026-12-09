"""Strict diagnostic v1 wire contract; only explicitly permitted metadata."""
import re
from uuid import UUID

from mta_project.storage.diagnostic import (
    DiagnosticBatch,
    DiagnosticEvent,
    DiagnosticSnapshot,
)
from mta_project.time_utils import normalize_calendar_time

MAX_BODY = 32768
MAX_INT = 2**63 - 1
STATES = frozenset([
    "IDLE",
    "WAIT_PAYMENT",
    "DISPENSING",
    "SUCCESS",
    "EMPTY",
    "SERVICE",
    "SERVICE_DISPENSING",
    "WAIT_CLEAR_DISPENSER",
    "WAIT_SHUTTER_CLOSE",
    "ERROR",
])
PM_STATES = frozenset([
    "IDLE",
    "STARTING",
    "WAIT_RESULT",
    "WAIT_DISPENSE",
    "FINISHING",
])
SOURCES = frozenset([
    "SYSTEM",
    "STATE",
    "INPUT",
    "OUTPUT",
    "TIMER",
    "PAYMENT",
    "UART",
    "EVENT",
    "STOCK",
    "NVS",
    "NETWORK",
    "DIAGNOSTICS",
    "SERVICE",
])
LEVELS = frozenset([
    "DEBUG",
    "INFO",
    "WARN",
    "ERROR",
])
COMMANDS = frozenset([
    "NONE",
    "START_PICTURE",
    "VEND_REQUEST",
    "READ_CARD",
    "VEND_REPORT",
    "CANCEL_LAST_TRANSACTION",
    "CANCEL_READ_CARD",
    "FINAL_PICTURE",
])
INPUTS = frozenset([
    "WANT_BUTTON",
    "MANUAL_DISPENSE",
    "SERVICE_DOOR",
    "SHUTTER",
    "CAN_EXIT",
    "NEXT_CAN",
    "TRAY",
])
OUTPUTS = frozenset([
    "MOTOR",
    "REFUND",
    "BUZZER",
    "WANT_WINDOW",
    "ARROW",
    "WANT_BUTTON_LED",
    "READY",
    "DISPENSE",
    "TAKE",
    "EMPTY",
    "ERROR",
])
TIMERS = frozenset([
    "ACK",
    "CARD_RESULT",
    "AUTH_RESULT",
    "DISPENSE_TIMEOUT",
    "EMPTY_CHECK_TIMEOUT",
    "SHUTTER_RECOVERY_TIMEOUT",
    "SESSION_RECOVERY_TIMEOUT",
    "TRAY_RECHECK_TIMEOUT",
    "SERVICE_DISPENSE_TIMEOUT",
    "MANUAL_HOLD",
])
PM_EVENTS = frozenset([
    "PAYMENT_STARTED",
    "PAYMENT_APPROVED",
    "PAYMENT_NO_CARD",
    "PAYMENT_DECLINED",
    "SALE_REPORTED",
    "REFUND_REQUEST_ACCEPTED",
    "PAYMENT_CYCLE_FINISHED",
    "PAYMENT_ERROR",
])
PM_ERRORS = frozenset([
    "NONE",
    "BAD_ARGUMENT",
    "BUSY",
    "ACK_TIMEOUT",
    "RESULT_TIMEOUT",
    "AUTH_TIMEOUT",
    "DISPLAY_ACK_TIMEOUT",
    "PROTOCOL",
    "REBOOT",
    "UNKNOWN_RESULT",
])
RESET_REASONS = frozenset([
    "UNKNOWN",
    "POWERON",
    "EXT",
    "SW",
    "PANIC",
    "INT_WDT",
    "TASK_WDT",
    "WDT",
    "DEEPSLEEP",
    "BROWNOUT",
    "SDIO",
    "USB",
    "JTAG",
    "EFUSE",
    "PWR_GLITCH",
    "CPU_LOCKUP",
])


def obj(value, required, optional=()):
    if not isinstance(value, dict):
        raise TypeError("Expected object")
    if not set(required) <= value.keys() or value.keys() - set(required) - set(optional):
        raise ValueError("Invalid fields")
    return value


def integer(value, low=0, high=MAX_INT):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("Invalid integer")
    return value


def boolean(value):
    if type(value) is not bool:
        raise ValueError("Invalid boolean")
    return value


def enum(value, choices):
    if not isinstance(value, str) or value not in choices:
        raise ValueError("Invalid enum")
    return value


def token(value, maximum=64):
    if not isinstance(value, str) or len(value) > maximum or re.fullmatch(r"[A-Za-z0-9_.-]+", value) is None:
        raise ValueError("Invalid identifier")
    return value


def boot_uuid(value):
    if not isinstance(value, str):
        raise TypeError("Invalid boot ID")
    parsed = UUID(value)
    if parsed.version != 4 or str(parsed) != value:
        raise ValueError("Expected canonical UUIDv4")
    return value


def nullable(fn):
    return lambda v: None if v is None else fn(v)


def fields(value, spec, required=()):
    obj(value, required, spec)
    return {key: spec[key](v) for key, v in value.items()}


def gpio(value):
    return fields(value, {key: boolean for key in INPUTS | OUTPUTS})


COUNTERS = [
    "uart_good_frames",
    "uart_bad_crc",
    "uart_discarded_bytes",
    "uart_raw_rx_bytes",
    "uart_ack_frames",
    "uart_card_frames",
    "uart_auth_frames",
    "uart_other_frames",
    "uart_invalid_length",
    "uart_partial_timeout",
    "uart_hw_break",
    "uart_hw_buffer_full",
    "uart_hw_fifo_overflow",
    "uart_hw_frame",
    "uart_hw_parity",
    "uart_peak_rx_pending",
    "pm_max_poll_gap_ms",
    "pm_max_update_us",
    "free_ram_bytes",
    "nvs_used_entries",
    "nvs_free_entries",
    "nvs_total_entries",
    "fifo_count",
    "fifo_sequence",
    "local_stock",
    "diagnostic_buffer_count",
    "diagnostic_dropped_events",
]
SNAPSHOT = {key: nullable(integer) for key in COUNTERS} | {
    "state": lambda v: enum(v, STATES),
    "payment_state": lambda v: enum(v, PM_STATES),
    "active_error": token,
    "motor_command": boolean,
    "inputs": lambda v: fields(v, {key: boolean for key in INPUTS}),
    "outputs": lambda v: fields(v, {key: boolean for key in OUTPUTS}),
    "gpio_levels": gpio,
    "payment_session_open": boolean,
    "payment_approved": boolean,
    "payment_cycle_finished": boolean,
    "payment_sale_accepted": boolean,
    "payment_fault_latch": boolean,
    "financial_uncertain": boolean,
    "payment_phase": lambda v: integer(v, 0, 6),
    "uart_hw_available": boolean,
    "fifo_head_id": nullable(token),
    "fifo_send_pending": boolean,
    "nvs_ready": boolean,
    "wifi_connected": boolean,
    "wifi_rssi": nullable(lambda v: integer(v, -127, 0)),
    "ntp_synced": boolean,
    "last_http_code": nullable(lambda v: integer(v, -32768, 599)),
}
# Explicit code-specific metadata. No free text, unknown keys or raw payloads.
EVENTS = {
    ("SYSTEM", "BOOT"): {"reset_reason": lambda v: enum(v, RESET_REASONS)},
    ("STATE", "CHANGED"): {"from": lambda v: enum(v, STATES), "to": lambda v: enum(v, STATES)},
    ("INPUT", "CHANGED"): {"input": lambda v: enum(v, INPUTS), "active": boolean},
    ("OUTPUT", "CHANGED"): {"output": lambda v: enum(v, OUTPUTS), "active": boolean},
    ("TIMER", "START"): {"timer": lambda v: enum(v, TIMERS), "duration_ms": integer},
    ("TIMER", "CANCEL"): {"timer": lambda v: enum(v, TIMERS)},
    ("TIMER", "TIMEOUT"): {"timer": lambda v: enum(v, TIMERS)},
    ("PAYMENT", "STATE_CHANGED"): {"from": lambda v: enum(v, PM_STATES), "to": lambda v: enum(v, PM_STATES)},
    ("PAYMENT", "TX"): {"command": lambda v: enum(v, COMMANDS), "bytes": integer, "written": integer},
    ("PAYMENT", "ACK_OK"): {"command": lambda v: enum(v, COMMANDS)},
    ("PAYMENT", "ACK_UNMATCHED"): {"command": lambda v: enum(v, COMMANDS)},
    ("PAYMENT", "CARD_RESULT"): {"value": lambda v: integer(v, 0, 255)},
    ("PAYMENT", "AUTH_RESULT"): {"value": lambda v: integer(v, 0, 255)},
    ("PAYMENT", "EVENT"): {"event": lambda v: enum(v, PM_EVENTS), "error": lambda v: enum(v, PM_ERRORS)},
    ("PAYMENT", "TIMEOUT"): {"timer": lambda v: enum(v, TIMERS), "command": lambda v: enum(v, COMMANDS)},
    ("UART", "COUNTERS"): {key: nullable(integer) for key in COUNTERS if key.startswith("uart_")},
    ("EVENT", "SAVED"): {"event_id": token},
    ("EVENT", "CONFIRMED"): {"event_id": token},
    ("EVENT", "HTTP_RESULT"): {"event_id": token, "http_code": lambda v: integer(v, -32768, 599), "confirmed": boolean},
    ("STOCK", "CHANGED"): {"old": integer, "new": integer},
    ("NVS", "ERROR"): {"code": lambda v: integer(v, 0, 2**32-1)},
    ("NETWORK", "CONNECTED"): {},
    ("NETWORK", "DISCONNECTED"): {},
    ("NETWORK", "HTTP_RESULT"): {"http_code": lambda v: integer(v, -32768, 599)},
    ("SERVICE", "START"): {},
    ("SERVICE", "END"): {},
}


def decode_batch(value):
    d = obj(value, ("protocol_version", "device_id", "firmware_version", "boot_id",
                    "dropped_events", "snapshot", "events"), ("reset_reason",))
    integer(d["protocol_version"], 1, 1)
    device = token(d["device_id"], 32)
    boot = boot_uuid(d["boot_id"])
    version = token(d["firmware_version"], 48)
    reset = nullable(lambda v: enum(v, RESET_REASONS))(d.get("reset_reason"))
    dropped = integer(d["dropped_events"])
    snapshot = None
    if d["snapshot"] is not None:
        s = obj(d["snapshot"], ("uptime_ms", "state"), SNAPSHOT)
        snapshot = DiagnosticSnapshot(integer(s["uptime_ms"]),
                                      fields({k: v for k, v in s.items() if k != "uptime_ms"}, SNAPSHOT, ("state",)))
    if not isinstance(d["events"], list) or len(d["events"]) > 16:
        raise ValueError("Invalid event list")
    events = []
    for item in d["events"]:
        e = obj(item, ("diag_seq", "uptime_ms", "occurred_at", "source", "level", "event_code", "data"))
        source = enum(e["source"], SOURCES)
        code = token(e["event_code"], 48)
        spec = EVENTS.get((source, code))
        if spec is None:
            raise ValueError("Unknown event code")
        required = () if (source, code) == ("UART", "COUNTERS") else tuple(spec)
        data = fields(e["data"], spec, required)
        events.append(DiagnosticEvent(integer(e["diag_seq"], 1), integer(e["uptime_ms"]),
                                      normalize_calendar_time(e["occurred_at"]), source,
                                      enum(e["level"], LEVELS), code, data))
    if len({e.diag_seq for e in events}) != len(events):
        raise ValueError("Duplicate event sequence")
    if snapshot is None and not events:
        raise ValueError("Empty batch")
    return DiagnosticBatch(device, boot, version, reset, dropped, snapshot, tuple(events))
