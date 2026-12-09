# CLI-OS-01.2 — Linux bootstrap increment
2026-12-09. Adds privileged Linux provisioning and strengthens scenario driver.
Fresh fixed-directory and account checks; hosted VM and pinned Python/target
checks; offline wheel installation into root-owned venv; dedicated DB group
for two authorized actors; two separate schema-10 fixtures; exact record
comparison for HISTORY/replay; UID/EUID checks; bounded interactive process
cleanup. No server runtime bypass. VM disposal is intended cleanup; never
run on real machine. No workflow yet: caller must verify exact runner and
target checkouts, build wheel, pass trusted arguments and publish evidence.
No tests executed. Bootstrap feasibility (venv ensurepip, migration imports,
runuser PTY, permissions) is unverified. Supplemental filesystem protection
cases, lock timing, full evidence manifest, Windows implementation and
workflow remain outstanding. This increment is not completion of CLI-OS-01.2.
