# CLI-OS-F03 — TokenElevation probe failure

2026-12-09. OPEN. Corrective iteration 1 authorized by chief engineer.
Original Windows bootstrap pilot: 48262060779, job 148158138852.
Artifact 16263527274, ZIP SHA256 b3215f3480d5e07f95f476387b16f2c61dbedc28522fe6dd17bc1af6ed0839e7.
Failure at identity phase: TokenElevation (class 20), variable-sized probe
reported Invalid token information size. PREVIEW cases were not reached.
Underlying Win32 error and returned size were not recorded, so exact
cause remains unconfirmed. This is a probe defect until further evidence.
Correction: query fixed DWORD buffer directly, validate returned byte count
and Boolean value, record API class, result/error and size on failures.
Keep all identity, elevation, group and integrity checks.
Same five PREVIEW cases, same server SHA, no changes to ACL policy,
server code, MTR core or system ancestor permissions.
Potential ancestor ACL incompatibility remains a separate investigation.
Closure requires successful practical token probe and evidence review.
