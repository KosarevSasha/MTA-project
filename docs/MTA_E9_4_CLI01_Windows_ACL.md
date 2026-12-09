# CLI-01 — Windows ACL policy approval and implementation increment

2026-12-09. Base 299a06edb21bb40094c2fbb7b99da953bc6a9ab4.
Chief engineer approved all eight rules from the preceding discussion:
local NTFS; SYSTEM/Administrators ownership; ordinary users read only;
no untrusted modification/deletion/replacement; inherited and ancestor rights
checked; no reparse points; unsupported ACL structures rejected; fail closed.

Implemented native handle-based DACL/owner inspection using standard ctypes,
fixed C:\ProgramData\MTA configuration paths, NTFS and local fixed drive
checks, reparse-point rejection, conservative ACE filtering and file reading
from checked handle. Ancestors may grant creation of unrelated children but
not deletion or other mutation rights. No dependency or runtime path override.
The fixed C: location is a deliberately restrictive MVP installation decision;
nonstandard installations must be reviewed, not silently redirected.
Conservative policy may reject existing Windows ACLs (including owners outside
the approved set and unexpected ACE types). Real Windows acceptance and
safe provisioning remain mandatory; this is not evidence that default
Windows installations work. No OS rights have been changed by this commit.
Added portable policy tests, not executed. Native calls, ABI, platform tests,
Ruff/ty, wheel, MTR registration and lock timing remain pending.
No HTTP schema admission or production changes.
