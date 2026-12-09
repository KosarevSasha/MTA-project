# CLI-01.3 — command adapter increment
2026-12-09. Base 2b38d3ea969f486128636c40dafcc3cb282a37c5.
Added argparse entry point, preview/apply/history, result/exit mapping,
preflight JSON with flush, interactive default refusal, explicit UUID for --yes,
fresh target comparison in service callback, history scope check and
maintenance_lock around autonomous operations. No direct SQL or hardware.
Added initial adapter tests; not executed. Windows configuration reading still
fails closed pending ACL policy and provisioning; native Windows identity
untested. No MTR registration/run. CLI-01 remains incomplete and unaccepted.
Maintenance sidecar requires appropriate filesystem permissions; existing
0600 sidecar may prevent another engineer from operating until trusted
administrator provisions it. Do not remove sidecars to resolve this.
Further tests needed: actual Linux/Windows authorization, schema-10 integration,
flush failure, interruption/uncertain commit, lock contention, file replacement,
history/preview, output delivery and wheel. No changes to HTTP admission,
SQL migrations, Inventory/Event Service, Monitor or firmware.
