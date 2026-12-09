# CLI-01.1 — initial implementation increment
2026-12-09. Architecture approval 0e5835aede7c2b97b50b99a64b6ebe9975fb933e.
Adds strict JSON registry, role/permission mapping, Linux direct UID identity and
root-owned no-link configuration traversal, plus initial registry tests.
Windows SID parsing is implemented for registry data; native token identity and
ACL verification are not implemented. Unsupported platforms deny access.
No CLI entry point or DB binding yet; no changes to accepted services.
This is a partial implementation, not a candidate for CLI-01 acceptance.
Tests added but not executed; Ruff/ty, actual filesystem permissions and
cross-platform evidence remain pending. Exact Windows ACL policy and trusted
MTR provisioning require resolution before full CLI-01 acceptance.
