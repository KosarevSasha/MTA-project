# CLI-01 preliminary regression candidate
2026-12-09. Base 8694e2438e449fda1c8e9c28ca6beb90354c3039.
Adds wheel entry-point metadata check and module --help outside source checkout,
plus native identity test against UID or whoami SID. Linux real file mode
negative check. Windows second test only confirms current SID is not a trusted
owner SID; NOT a Windows DACL test. No production config creation or ACL changes.
Initial regression MTR-INT-040 proposed on existing L4 matrix. Expected tests
931 per environment (867 accepted baseline + 64 new cases: 27 registry,
6 bindings, 6 command, 7 integration, 16 ACL policy, 2 native tests).
No skips/failures/errors permitted. This initial run does NOT prove protected
configuration end-to-end on either OS. Full installation provisioning,
native positive/negative ACL tests and timing evidence remain separate gates.
Do not accept CLI-01 based solely on a successful preliminary run.
