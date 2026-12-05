# Operational migrations

Version 001 is the explicit BASELINE using the original root SQL files. Subsequent scripts are named 002_name.sql, 003_name.sql, etc. Applied scripts are immutable. Scripts must not manage transactions, PRAGMAs, attached databases, or the migration ledger. Each script must also be replayable on the empty reference schema. Stop all application writers before applying. Use a new backup path for each apply invocation. No production migration is included yet.
