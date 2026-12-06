# E5.1–E5.2 — Conflict Registry, DEV design rev 1.0

C1–C8 approved 06.12.2026. DB4/DB10: two tables, three conflict types,
SHA-256 lookup plus exact comparison, OPEN/UNDER_REVIEW/RESOLVED,
automatic reopening, append-only transition history, separate transaction,
explicit schema migration 1 -> 2. No FK on incoming event_id.

002 adds only tables, indexes and history append-only triggers. No historical
data rewrite. Hash index deliberately nonunique to allow collisions; service
must serialize lookup and insert with BEGIN IMMEDIATE and compare exact
canonical identity. No AUTOINCREMENT added; integer PK follows DB4. Existing
server accepts schema 0/1/2 for this additive-only intermediate DEV step.
Conflict handling remains E4 (503). E5 integration must explicitly establish
schema compatibility before enabling persistent conflict handling.

Service owns status/history atomicity, UTC formatting, monotonic last_seen_at
despite clock regression, safe payload policy and exact grouping. DDL checks
structural constraints and valid transition shapes, not current-state linkage
or authorization. History cannot be edited/deleted through ordinary SQL.
Direct manual changes are not a supported workflow. SYSTEM reserved.
UNCOMPARABLE remains 503 pending policy. Payload redaction and full identity
comparison must be reconciled without storing sensitive payment/auth data.
No PROD authorization; E3 deployment conditions remain.
