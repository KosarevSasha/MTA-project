# DS-04 correction 2
Target 07d616466d62174f4f60faa992458ac3e3435541; same 66 tests per OS and 180-second pytest bound.
Correction 1 run 48285906456: 49 s, 66/66 Linux and 64/66 Windows;
Windows original ZIP and seven manifest files independently verified.
DIAG-F08 byte equality of HTTP assets instead of newline-normalized text.
DIAG-F09 explicit UTF-8 stdout/stderr and Python child environment,
backslashreplace for unencodable console characters. Original log bytes
retained. Read completed JUnit even on pytest nonzero exit; no change
to success gate. Prior timeout logging and independent checks retained.
No runtime server, MTR core, production or hardware changes. No browser
execution. Defect closure contingent on repeat and evidence review.
