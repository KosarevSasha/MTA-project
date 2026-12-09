# CLI-OS-01.3 — Windows interactive console increment
2026-12-09. Adds test-only native ConPTY transport (C#), entrypoint invoking
unchanged CLI main with real console handles, and OS-09 orchestration.
LogonUser interactive token + CreateProcessAsUserW with pseudoconsole
attribute. No password on command line; cleared environment; actual
process token and isatty checked before revocation. Prompt barrier then
protected registry replacement and y+CR. Combined console transcript
(not separate stdout/stderr) is retained; unique denial JSON and exit 3.
No application or MTR core changes. NOT compiled or executed on Windows.
Potential blockers: CreateProcessAsUser privileges on hosted runner,
ConPTY cross-user session compatibility, VT wrapping/escape parsing,
bounded console shutdown and Python venv launcher behavior. No bypass or
noninteractive fallback; failure is incomplete evidence. DB before/after
checks and full bootstrap integration still required. Credentials and
ACLs have not actually been created. Next integrate Windows fixtures and
run an isolated pilot. Original Linux archive issue remains open.
