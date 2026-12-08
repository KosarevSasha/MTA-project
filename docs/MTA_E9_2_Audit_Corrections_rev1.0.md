# E9.2 audit corrections — SC36–SC38

Chief engineer approved SC36–SC38 on 2026-12-08.
E9-F02 correction iteration 1: unrestricted BEFORE UPDATE trigger checks
both original and destination referenced conflict IDs, including rowid aliases.
Existing gap guard already covers all UPDATE forms; test both move and replacement.
SC37: apply_pending validates gap progress, fault chronology and stock semantic
integrity when entering schema 9, including no-op apply. No repair or backup
creation for rejected no-op. SC38: 59 new cases (32 conflict, 24 gap, 3 semantic).
Expected total 714 per HTTP schema 6/8 environment, 2856 across L4.
Unreleased 009 SQL/checksum changed; discard old disposable schema-9 candidates.
Migrations 001–008, runtime, CLI and PROD unchanged. Acceptance pending MTR.
