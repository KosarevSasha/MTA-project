# E9.3 service architecture — approved decisions SC39–SC45

2026-12-08. Chief engineer approved SC39–SC45 and E9.3 roadmap.
SC39: services/inventory.py owns stock read, range checks, quantity/revision/updated_at mutation.
SC40: caller supplies transaction and connection; Inventory Service never opens a connection, begins, commits or rolls back a transaction, creates events or acknowledges devices.
SC41: relative mutation for SALE (-1), LOAD (+N), UNLOAD (-N); absolute mutation for STOCK_CORRECTION; shared validation and persistence.
SC42: schema 9 revision increments exactly once per successful stock change, never for replay, rejection or read.
SC43: schemas 0–6 retain quantity-only semantics; 8 adds updated_at; 9 adds revision. Schema 7 remains blocked; schema 9 startup remains blocked pending separate admission.
SC44: services/stock_correction.py owns validation, idempotency, expected quantity/revision comparison, references, history and transaction; delegates stock mutation.
SC45: correction service independent of FastAPI, CLI, Monitor, ESP32; structured result; trusted operator identity boundary, exact authorization deferred E9.4.

Roadmap: E9.3.1 architecture; E9.3.2 audit all stock writers; E9.3.3 Inventory Service; E9.3.4 Event Service integration; E9.3.5 correction contract and algorithm; E9.3.6 implementation; E9.3.7 MTR targeted and regression tests; E9.3.8 audit and acceptance.
No runtime code, migration or PROD changes authorized by this record alone. Unresolved interfaces require further design review.
