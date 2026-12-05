# A08 — Performance acceptance and deferred work

Decision: 2026-12-05, agreed with project engineer. A08 accepted for current DEV scope; STRESS and optimization explicitly deferred, not passed or implemented.

Benchmark commit: 3ab5c0224e7552ac4d94dee09e52d7d674479b83. Windows 10, Python 3.14.8, SQLite 3.53.1. Single runs per profile with and without tracemalloc. All six runs PASS. Ruff and ty passed; previous full regression 135 tests at edfe9f8.

| Metric | SMALL | MEDIUM | LARGE |
|---|---:|---:|---:|
| Devices | 1 | 10 | 50 |
| Sales | 1000 | 10000 | 100000 |
| Events | 5000 | 50000 | 500000 |
| Database bytes | 737280 | 6905856 | 70131712 |
| Backup bytes | 741376 | 6909952 | 70135808 |
| Generate seconds | 0.054327 | 0.331599 | 2.926518 |
| Inspect legacy seconds | 0.078288 | 0.237640 | 1.023607 |
| Integrity/FK seconds | 0.006708 | 0.084881 | 0.967951 |
| Capture seconds | 0.058194 | 0.543035 | 5.657606 |
| Baseline seconds | 0.283444 | 2.528759 | 26.380247 |
| Migration with report seconds | 0.413986 | 3.654020 | 39.311311 |
| Migration without report seconds | 0.280758 | 2.662335 | 26.043869 |
| Inspect migrated seconds | 0.011943 | 0.087580 | 0.939045 |
| Capture Python peak bytes | 433900 | 4301477 | 42674414 |
| Migration with report Python peak bytes | 466993 | 4337967 | 42727746 |

Time and Python allocation growth are approximately linear over tested sizes. Reporting adds approximately 13.27 seconds at LARGE. These are synthetic data and one-run measurements, not production capacity limits. tracemalloc excludes native SQLite allocations and total process RSS. No FirstVDS measurements. Benchmark migration adds a nullable column, not a full table rebuild.

## Deferred engineering backlog

- OPT-01: bound memory during historical row digest calculation while retaining deterministic, order-independent and duplicate-sensitive preservation checks.
- OPT-02: reuse verified snapshots for reporting where transaction and column-projection semantics permit; do not weaken preservation checks.
- OPT-03: run STRESS (100 devices, 1 million sales, 5 million events), repeat benchmark before and after optimization.
- OPT-04: measure peak process memory, disk usage and maintenance duration on representative Linux/VPS staging resources, including full table rebuild.

Revisit before fleet expansion or when expected maintenance resource/time budget approaches tested limits; assess actual VPS headroom before production migration. No stress run required for current DEV acceptance. A09 remains open. Production deployment not authorized by this decision.
