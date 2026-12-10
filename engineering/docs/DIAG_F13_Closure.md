# DIAG-F13 functional closure
Correction 1 run 48494844309, 2026-12-10 07:20:47–07:28:38 UTC, 471 s.
All four OS/schema combinations: INT01-01..10 PASS (40/40);
1021 pytest passed each (4084/4084), no skips reported; Ruff/ty exit 0.
Original logs reviewed. Windows job exit 1 after successful functional checks
because TemporaryDirectory cleanup raised WinError 32 on commercial.db.
Linux jobs passed. F13 functional verification complete; formal closure
scoped to isolation defect; overall integration acceptance withheld pending F14.
Independent ZIP verification and permanent archive pending. Runtime target abd1ecbdd4191208518ebd737cdbddc62545bf48.
