# DS-04 pilot 01
Target 6108699f13e022cc1ad266d91c2bf38279c25edd. 14 storage + 23 ingestion + 21 reader + 8 monitor
tests = 66 per OS, 132 total. Ubuntu 26.04 and Windows 2025, Python 3.14.10,
uv 0.13.13 locked dependencies. Ruff and ty on ten relevant Python files;
additional node --check using hosted image Node version (recorded, not pinned).
Exact count, no skips/errors/failures, all static checks zero exit.
Original reports, logs and manifest retained. Separate targeted pilot,
not formal MTR L4 acceptance. No changes to MTR core, previous workflow or
server source. No browser execution, full lifespan/regression, concurrency,
capacity, ESP or production deployment in this pilot.
