# E9-F08 — CLI platform static diagnostics

2026-12-09. OPEN; corrective iteration 1/3 authorized by chief engineer.
INT-040 run 48251861339 attempt 1, target f647cfaf6a8efd7546b98b1da6d06703262584b8, FAILED.
Original report SHA256 d12ab0a4392a7064d0a6aa6fae0e08eb28ca98ce41fa4f150b99897b6f4425c2.
ty: 6 unresolved attributes per Linux job (WinDLL/get_last_error), 4 per Windows job (O_DIRECTORY/O_NOFOLLOW/O_NONBLOCK). Add explicit fail-closed platform guards inside native functions, no diagnostic suppression or fallback.
INT-041 L4 RELEASE, parent INT-040; 932 tests per environment; zero failures/errors/skips. Closure requires verified regression and engineering acceptance. No PROD or HTTP schema admission.
