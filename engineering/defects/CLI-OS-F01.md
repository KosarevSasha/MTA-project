# CLI-OS-F01 — Linux pilot provisioning failure
2026-12-09. OPEN; first pilot run 48257380406, job 148142358001.
Artifact 16260394477, ZIP SHA256 cf9ec9d61588a5ecf5203db84e80afb97712cc888d42b87d2f038e4450c9919a.
Original log confirms successful target build, wheel install, fixture preparation,
then first non-root identity probe failed importing encodings. Base executable
remained under /home/runner/.local/share/uv/python; fallback prefix /install.
Probable cause inaccessible base runtime, not proven by a permission probe.
No mandatory scenario reached; classify provisioning ERROR, not CLI failure.
Secondary report read FileNotFoundError obscured subprocess exit.
Correction 1: copy complete pinned base runtime under new root-owned fixture
directory, normalize permissions only there, verify relocated base prefix and
stdlib imports, create venv using relocated interpreter; explicit missing-report
diagnostic. No existing home directory permissions changed. Same target and
19 mandatory subcases, no MTR core or server modifications. Previous run retained.
Closure requires successful practical repeat and evidence verification.
