-- mta: rebuild
DROP TRIGGER stock_corrections_conflict_identity_guard;
DROP TRIGGER stock_corrections_conflict_delete_guard;
DROP TRIGGER stock_corrections_conflict_replace_guard;

CREATE TABLE stock_corrections_new (
    correction_id TEXT NOT NULL PRIMARY KEY CHECK (
        length(correction_id) = 36
        AND substr(correction_id,9,1) = '-' AND substr(correction_id,14,1) = '-'
        AND substr(correction_id,19,1) = '-' AND substr(correction_id,24,1) = '-'
        AND length(replace(correction_id,'-','')) = 32
        AND replace(correction_id,'-','') NOT GLOB '*[^0-9a-f]*'
        AND substr(correction_id,15,1) = '4' AND substr(correction_id,20,1) IN ('8','9','a','b')
    ),
    device_id TEXT NOT NULL REFERENCES devices(device_id),
    product_id TEXT NOT NULL REFERENCES products(product_id),
    old_quantity INTEGER NOT NULL CHECK (typeof(old_quantity) = 'integer' AND old_quantity >= 0),
    new_quantity INTEGER NOT NULL CHECK (typeof(new_quantity) = 'integer' AND new_quantity >= 0),
    old_revision INTEGER NOT NULL CHECK (typeof(old_revision) = 'integer' AND old_revision >= 0
        AND old_revision < 9223372036854775807),
    new_revision INTEGER NOT NULL CHECK (typeof(new_revision) = 'integer' AND new_revision = old_revision + 1),
    reason_code TEXT NOT NULL CHECK (reason_code IN (
        'PHYSICAL_LOSS','DAMAGED_PRODUCT','INVENTORY_MISMATCH','NVS_RECOVERY',
        'FIFO_RECOVERY','ACCOUNTING_ERROR','ENGINEERING_RECOVERY','OTHER'
    )),
    reason TEXT NOT NULL CHECK (typeof(reason) = 'text' AND length(trim(reason, char(9,10,11,12,13,32))) > 0),
    operator_id TEXT NOT NULL CHECK (typeof(operator_id) = 'text' AND length(trim(operator_id, char(9,10,11,12,13,32))) > 0),
    applied_at TEXT NOT NULL CHECK (applied_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]Z'),
    related_conflict_id INTEGER REFERENCES event_conflicts(conflict_id),
    related_gap_id INTEGER REFERENCES event_sequence_gaps(gap_id),
    notes TEXT CHECK (notes IS NULL OR typeof(notes) = 'text'),
    CHECK (old_quantity != new_quantity)
) WITHOUT ROWID;

INSERT INTO stock_corrections_new (
    correction_id,device_id,product_id,old_quantity,new_quantity,old_revision,new_revision,
    reason_code,reason,operator_id,applied_at,related_conflict_id,related_gap_id,notes
)
SELECT correction_id,device_id,product_id,old_quantity,new_quantity,old_revision,new_revision,
    reason_code,reason,operator_id,applied_at,related_conflict_id,related_gap_id,notes FROM stock_corrections;

DROP TABLE stock_corrections;
ALTER TABLE stock_corrections_new RENAME TO stock_corrections;

CREATE INDEX stock_corrections_device_product ON stock_corrections(device_id,product_id,new_revision);
CREATE INDEX stock_corrections_conflict ON stock_corrections(related_conflict_id);
CREATE INDEX stock_corrections_gap ON stock_corrections(related_gap_id);

CREATE TRIGGER stock_corrections_no_update BEFORE UPDATE ON stock_corrections
BEGIN
    SELECT RAISE(ABORT, 'Stock correction history is append-only');
END;
CREATE TRIGGER stock_corrections_no_delete BEFORE DELETE ON stock_corrections
BEGIN
    SELECT RAISE(ABORT, 'Stock correction history is append-only');
END;
CREATE TRIGGER stock_corrections_no_replace BEFORE INSERT ON stock_corrections
WHEN EXISTS (SELECT 1 FROM stock_corrections WHERE correction_id = NEW.correction_id)
BEGIN
    SELECT RAISE(ABORT, 'Stock correction history is append-only');
END;
CREATE TRIGGER stock_corrections_reference_guard BEFORE INSERT ON stock_corrections
WHEN (NEW.related_conflict_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM event_conflicts WHERE conflict_id=NEW.related_conflict_id AND device_id=NEW.device_id
)) OR (NEW.related_gap_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM event_sequence_gaps WHERE gap_id=NEW.related_gap_id AND device_id=NEW.device_id
))
BEGIN
    SELECT RAISE(ABORT, 'Invalid stock correction reference');
END;

-- A referenced conflict must retain its identity; normal status updates remain allowed.
CREATE TRIGGER stock_corrections_conflict_identity_guard
BEFORE UPDATE ON event_conflicts
WHEN ((NEW.conflict_id IS NOT OLD.conflict_id OR NEW.device_id IS NOT OLD.device_id)
AND EXISTS (SELECT 1 FROM stock_corrections WHERE related_conflict_id=OLD.conflict_id))
OR (NEW.conflict_id IS NOT OLD.conflict_id
AND EXISTS (SELECT 1 FROM stock_corrections WHERE related_conflict_id=NEW.conflict_id))
BEGIN
    SELECT RAISE(ABORT, 'Referenced conflict identity is immutable');
END;
CREATE TRIGGER stock_corrections_conflict_delete_guard BEFORE DELETE ON event_conflicts
WHEN EXISTS (SELECT 1 FROM stock_corrections WHERE related_conflict_id=OLD.conflict_id)
BEGIN
    SELECT RAISE(ABORT, 'Referenced conflict cannot be deleted');
END;
CREATE TRIGGER stock_corrections_conflict_replace_guard BEFORE INSERT ON event_conflicts
WHEN EXISTS (SELECT 1 FROM stock_corrections WHERE related_conflict_id=NEW.conflict_id)
BEGIN
    SELECT RAISE(ABORT, 'Referenced conflict cannot be replaced');
END;
