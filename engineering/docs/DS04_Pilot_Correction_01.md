# DS-04 correction 1
Target b1940eaf1231a5fa0d1fdecea7f08e20fcc06dd6; same 66 tests per OS and same 180-second pytest bound.
DIAG-F07: original run 48284681928 timed out on both OS, 205 s total.
No original completed functional count. ASGI test lifecycle corrected;
exact original hanging test not proven. Preserve stdout/stderr directly
to files, verbose pytest progress, faulthandler dump after 30 s,
elapsed time per check, independent Ruff/ty/Node commands even on pytest
timeout. All original gates remain; Node version recorded. No MTR core,
production or hardware changes. No browser execution in this pilot.
