# DIAG-01 — approved prototype diagnostic architecture rev 1.0

2026-12-09. Chief engineer Alexander approved in chat «Разработка серверной части 3»:
> Утверждаю DG01–DG05 единым пакетом

SC108 applies. Purpose: remote engineering observation of the physical MTA-001
under normal apparatus power, without USB Serial Monitor, for investigation of
mechanics, Vendista UART, power/noise, network and event delivery. No industrial
scale-out, remote control, production migration or deployment authorization.

## Basis
Firmware supplied by chief engineer: MTA_Firmware_v0_4_13_Test_Load_Sync.ino,
PaymentManager.h, PaymentManager.cpp, README_RU.md. Physical flashed version
still to confirm; README reports v0.4.12 physical demo tests, v0.4.13 awaiting
confirmation. E8 checkpoint 3a812060f83014646a2c21204690c59fb4094c46.
Current server documentation head before this record: 636e8b9639e93f7dff0a4c2a1f808225b1eaae37.
No claim of compiled new firmware, running diagnostic endpoint or hardware test.

## DG01 — data
Snapshot groups SYSTEM (version, uptime, reset, free RAM), STATE (state, fault,
readiness), INPUT (raw GPIO and interpreted inputs), OUTPUT (commanded outputs,
not proof of physical actuation), PAYMENT (PM state, phase, financial uncertainty),
UART (frame/parser/hardware counters and availability), STOCK (local count),
FIFO (count, sequence, head ID, delivery), NVS (readiness/errors/basic metrics),
NETWORK (Wi-Fi, RSSI, NTP, HTTP results), DIAGNOSTICS (buffer and drops).
Events SYSTEM, STATE, INPUT, OUTPUT, TIMER, PAYMENT, UART, EVENT, STOCK, NVS,
NETWORK, SERVICE: significant changes, commands/results and failure reasons.
Keep familiar Serial prefixes in safe presentation. No card/PAN or raw UART
payloads, credentials or arbitrary sensitive packet dumps. No remote Serial
commands, payment actions, stock changes, FIFO/NVS edits or reset commands.
Initial snapshot need not list every FIFO record.

## DG02 — firmware capture and transport
DiagnosticManager observes, does not decide or drive GPIO. One structured source
for local Serial presentation and remote telemetry. Nonblocking bounded RAM
queue independent of commercial persistent FIFO; no new diagnostic NVS writes.
Initial tunables: 128 records, batches <=16, snapshot 2 s, send attempt 2 s,
extended NVS metrics 10 s, producer wait 0 ms. Measure memory/timing before
acceptance. On overflow discard oldest eligible diagnostic record, count losses;
preserve original metadata on retry. RAM backlog lost on reboot, explicitly show
limitations. Hardware UART callback only counts errors; no HTTP/formatting there.
Commercial FIFO first, heartbeat second, diagnostics third. Existing HTTP
timeout can block a shared network task; priority alone insufficient. Bound
diagnostic transport budget and measure interference, separate task only if
necessary. No mechanical-cycle blocking or commercial acknowledgement changes.

## DG03 — protocol
HTTPS JSON POST /api/v1/diagnostics, existing per-device authentication.
Envelope protocol_version=1, device_id, firmware_version, boot_id,
dropped_events, snapshot, events (up to 16). Snapshot contains uptime_ms and
typed fields. Events diag_seq, uptime_ms, occurred_at nullable, source, level,
event_code, data. Server assigns received_at. Monotonic sufficiently wide
uptime; never invent occurrence time when NTP unavailable. New boot_id per
boot, diagnostic sequence independent of commercial NVS sequence.
Identity (device_id, boot_id, diag_seq); exact repeats deduplicated.
Commit before diagnostic acknowledgement. Wire limits, strict schema,
acknowledgement details, divergent duplicate behavior, snapshot ordering and
in-flight buffer semantics to be specified narrowly in implementation contract;
do not silently discard conflicts or present stale snapshot as current.
No modification of v1 commercial wire contract.

## DG04 — storage
Separate mta_diag.db, no operational writes. Three tables initially:
diag_boots (device/boot, version, reset_reason, first/last receipt);
diag_snapshots (latest snapshot per boot, uptime, receipt, data_json);
diag_events (device/boot/seq, uptime, occurrence, receipt, category, level,
code, data_json). Significant counter changes in events preserve history.
Diagnostic storage failure must not block operational API. Bound request and
storage sizes, provisional 100 MB database budget, no automatic history
deletion initially; warn/refuse new records at limit pending engineering
maintenance. Actual enforcement must consider SQLite WAL and disk headroom.
No schema 9/10 HTTP admission, no change to operational DB or E9 corrections.

## DG05 — observation
Add engineering page to existing Monitor, existing operator authentication.
Current state, diagnostic freshness, GPIO, PaymentManager and UART,
local/remote stock distinguished, FIFO/NVS/network/system, chronological
journal, category filter, copy Serial-style text and export JSON for analysis.
Distinguish unavailable counters from zero, unknown time from server receipt,
losses and old boot data from live state, terminal ACK from final bank result.
No WebSocket or separate telemetry infrastructure required initially.

## Acceptance criteria (actual apparatus)
1. Normal power, no USB.
2. Current snapshot visible in browser.
3. Input changes and motor commands visible.
4. Vendista exchange sequence visible.
5. UART error counters visible.
6. NVS/FIFO/local stock visible.
7. Journal export usable for analysis.
8. Apparatus continues during Wi-Fi loss.
9. Diagnostic losses explicitly accounted.
10. No disruption to commercial exchange.
11. No violation of mechanical timing.
All eleven required for practical DIAG-01 readiness. Intermediate useful
increments allowed, no claim of final acceptance from emulator alone.

## Execution order
DIAG-01.1 source audit complete within supplied-source scope, not physical proof.
DIAG-01.2 DG01–DG05 approved.
DIAG-01.3 minimal server receiver, isolated storage and simple journal.
DIAG-01.4 ESP32 DiagnosticManager and capture.
DIAG-01.5 emulator then real controller end-to-end.
DIAG-01.6 extend GPIO, PM, timers, UART, NVS, FIFO observation.
DIAG-01.7 autonomous normal-power trials and engineering acceptance.

Start with isolated DEV/TEST based on existing supported operational schema,
prefer E8 checkpoint for runtime baseline; E9 remains deferred/incomplete under
SC108. Keep code changes narrow, preserve regression and safety gates.
No FirstVDS, production credentials, real payments, flash/NVS erasure, or
deployment without separately agreed target and procedure.
