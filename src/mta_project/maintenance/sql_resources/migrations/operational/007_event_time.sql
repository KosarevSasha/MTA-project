-- mta: rebuild
DROP TRIGGER event_sequence_gap_source_insert;
DROP TRIGGER event_sequence_gap_identity_update;
DROP TRIGGER event_sequence_gap_delete;
DROP TRIGGER event_sequence_gap_overlap_insert;
DROP TRIGGER events_v2_update_guard;
DROP TRIGGER events_v2_delete_guard;
DROP TRIGGER events_v2_replace_guard;
DROP TRIGGER sequence_gap_initial_status;
DROP TRIGGER sequence_gap_transition_guard;
DROP TRIGGER sequence_gap_progress_guard;

CREATE TABLE events_new (
    event_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL REFERENCES devices(device_id),
    event_type TEXT NOT NULL,
    session_id TEXT,
    created_at TEXT,
    data TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(data)),
    api_version INTEGER NOT NULL DEFAULT 1
        CHECK (typeof(api_version) = 'integer' AND api_version IN (1, 2)),
    event_seq INTEGER CHECK (event_seq IS NULL OR (typeof(event_seq) = 'integer' AND event_seq BETWEEN 1 AND 9999999999)),
    boot_id TEXT CHECK (boot_id IS NULL OR (length(boot_id) = 32 AND boot_id NOT GLOB '*[^0-9a-f]*')),
    boot_seq INTEGER CHECK (boot_seq IS NULL OR (typeof(boot_seq) = 'integer' AND boot_seq BETWEEN 1 AND 9007199254740991)),
    uptime_ms INTEGER CHECK (uptime_ms IS NULL OR (typeof(uptime_ms) = 'integer' AND uptime_ms BETWEEN 0 AND 9007199254740991)),
    device_time TEXT,
    received_at TEXT,
    CHECK (created_at IS device_time),
    CHECK (
        (api_version = 1 AND created_at IS NOT NULL AND event_seq IS NULL AND boot_id IS NULL AND boot_seq IS NULL AND uptime_ms IS NULL)
        OR (api_version = 2 AND event_seq IS NOT NULL AND boot_id IS NOT NULL AND boot_seq IS NOT NULL
            AND uptime_ms IS NOT NULL AND event_id = device_id || '-E' || printf('%010d', event_seq))
    )
);
INSERT INTO events_new SELECT event_id,device_id,event_type,session_id,created_at,data,api_version,event_seq,boot_id,boot_seq,uptime_ms,created_at,NULL FROM events;
DROP TABLE events;
ALTER TABLE events_new RENAME TO events;
CREATE UNIQUE INDEX events_device_sequence ON events(device_id,event_seq) WHERE event_seq IS NOT NULL;

CREATE TABLE sales_new (
    sale_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    device_id TEXT NOT NULL REFERENCES devices(device_id),
    product_id TEXT NOT NULL REFERENCES products(product_id),
    price INTEGER NOT NULL CHECK (price > 0),
    payment TEXT NOT NULL,
    dispense TEXT NOT NULL,
    sold_at TEXT,
    event_id TEXT NOT NULL UNIQUE REFERENCES events(event_id),
    received_at TEXT,
    UNIQUE (device_id, session_id)
);
INSERT INTO sales_new SELECT sale_id,session_id,device_id,product_id,price,payment,dispense,sold_at,event_id,NULL FROM sales;
INSERT INTO sqlite_sequence (name, seq)
SELECT 'sales_new', seq FROM sqlite_sequence WHERE name='sales'
AND NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name='sales_new');
UPDATE sqlite_sequence SET seq=MAX(seq, COALESCE((SELECT seq FROM sqlite_sequence WHERE name='sales'), seq))
WHERE name='sales_new';
DROP TABLE sales;
ALTER TABLE sales_new RENAME TO sales;
CREATE INDEX sales_device_time ON sales(device_id,sold_at DESC);

CREATE TABLE device_errors_new (
    error_id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id TEXT NOT NULL REFERENCES devices(device_id),
    error_code TEXT NOT NULL,
    occurred_at TEXT,
    cleared_at TEXT,
    set_event_id TEXT NOT NULL UNIQUE REFERENCES events(event_id),
    clear_event_id TEXT UNIQUE REFERENCES events(event_id),
    details TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(details)),
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'CLEARED')),
    CHECK ((status = 'ACTIVE' AND clear_event_id IS NULL AND cleared_at IS NULL)
        OR (status = 'CLEARED' AND clear_event_id IS NOT NULL)),
    CHECK (occurred_at IS NULL OR cleared_at IS NULL OR cleared_at >= occurred_at)
);
INSERT INTO device_errors_new SELECT error_id,device_id,error_code,occurred_at,cleared_at,set_event_id,clear_event_id,details,CASE WHEN clear_event_id IS NULL THEN 'ACTIVE' ELSE 'CLEARED' END FROM device_errors;
INSERT INTO sqlite_sequence (name, seq)
SELECT 'device_errors_new', seq FROM sqlite_sequence WHERE name='device_errors'
AND NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name='device_errors_new');
UPDATE sqlite_sequence SET seq=MAX(seq, COALESCE((SELECT seq FROM sqlite_sequence WHERE name='device_errors'), seq))
WHERE name='device_errors_new';
DROP TABLE device_errors;
ALTER TABLE device_errors_new RENAME TO device_errors;
CREATE UNIQUE INDEX device_errors_one_active_per_code ON device_errors(device_id,error_code) WHERE status = 'ACTIVE';
CREATE INDEX device_errors_device_timeline ON device_errors(device_id,occurred_at DESC);

ALTER TABLE inventory ADD COLUMN updated_at TEXT;

CREATE TRIGGER event_sequence_gap_source_insert
BEFORE INSERT ON event_sequence_gaps
WHEN NOT EXISTS (
    SELECT 1 FROM events WHERE event_id = NEW.detected_by_event_id
        AND device_id = NEW.device_id AND event_seq = NEW.seq_to + 1
)
BEGIN
    SELECT RAISE(ABORT, 'Invalid gap source event');
END;

CREATE TRIGGER event_sequence_gap_identity_update
BEFORE UPDATE ON event_sequence_gaps
WHEN NEW.gap_id IS NOT OLD.gap_id OR NEW.device_id IS NOT OLD.device_id
    OR NEW.seq_from IS NOT OLD.seq_from OR NEW.seq_to IS NOT OLD.seq_to
    OR NEW.detected_at IS NOT OLD.detected_at OR NEW.detected_by_event_id IS NOT OLD.detected_by_event_id
BEGIN
    SELECT RAISE(ABORT, 'Gap identity is immutable');
END;

CREATE TRIGGER event_sequence_gap_delete
BEFORE DELETE ON event_sequence_gaps
BEGIN
    SELECT RAISE(ABORT, 'Gap history cannot be deleted');
END;

CREATE TRIGGER event_sequence_gap_overlap_insert
BEFORE INSERT ON event_sequence_gaps
WHEN EXISTS (
    SELECT 1 FROM event_sequence_gaps WHERE gap_id = NEW.gap_id OR
        (device_id = NEW.device_id AND seq_from <= NEW.seq_to AND seq_to >= NEW.seq_from)
)
BEGIN
    SELECT RAISE(ABORT, 'Overlapping or repeated gap');
END;

CREATE TRIGGER events_v2_update_guard
BEFORE UPDATE ON events
WHEN OLD.api_version = 2 OR NEW.api_version = 2
BEGIN
    SELECT RAISE(ABORT, 'V2 event history is immutable');
END;

CREATE TRIGGER events_v2_delete_guard
BEFORE DELETE ON events
WHEN OLD.api_version = 2
BEGIN
    SELECT RAISE(ABORT, 'V2 event history is immutable');
END;

CREATE TRIGGER events_v2_replace_guard
BEFORE INSERT ON events
WHEN EXISTS (
    SELECT 1 FROM events e WHERE e.api_version = 2 AND
        (e.event_id = NEW.event_id OR
         (e.device_id = NEW.device_id AND e.event_seq = NEW.event_seq))
)
BEGIN
    SELECT RAISE(ABORT, 'V2 event history cannot be replaced');
END;

CREATE TRIGGER sequence_gap_initial_status
BEFORE INSERT ON event_sequence_gaps
WHEN NEW.status <> 'OPEN' OR EXISTS (
    SELECT 1 FROM events e WHERE e.device_id = NEW.device_id
        AND e.event_seq BETWEEN NEW.seq_from AND NEW.seq_to
)
BEGIN
    SELECT RAISE(ABORT, 'New gap must be open and empty');
END;

CREATE TRIGGER sequence_gap_transition_guard
BEFORE UPDATE ON event_sequence_gaps
WHEN (OLD.status IN ('RECOVERED', 'RESOLVED') AND
      (NEW.status IS NOT OLD.status OR NEW.closed_at IS NOT OLD.closed_at
       OR NEW.closed_by IS NOT OLD.closed_by OR NEW.resolution_note IS NOT OLD.resolution_note))
    OR (OLD.status = 'PARTIAL' AND NEW.status = 'OPEN')
    OR (NEW.status = 'RESOLVED' AND OLD.status <> 'RESOLVED' AND
        (SELECT COUNT(*) FROM events e WHERE e.device_id = NEW.device_id
         AND e.event_seq BETWEEN NEW.seq_from AND NEW.seq_to) = NEW.seq_to - NEW.seq_from + 1)
BEGIN
    SELECT RAISE(ABORT, 'Invalid gap status transition');
END;

CREATE TRIGGER sequence_gap_progress_guard
BEFORE UPDATE ON event_sequence_gaps
WHEN (NEW.status = 'OPEN' AND EXISTS (
        SELECT 1 FROM events e WHERE e.device_id = NEW.device_id
            AND e.event_seq BETWEEN NEW.seq_from AND NEW.seq_to))
    OR (NEW.status = 'PARTIAL' AND (
        SELECT COUNT(*) FROM events e WHERE e.device_id = NEW.device_id
            AND e.event_seq BETWEEN NEW.seq_from AND NEW.seq_to
        ) NOT BETWEEN 1 AND NEW.seq_to - NEW.seq_from)
    OR (NEW.status = 'RECOVERED' AND (
        SELECT COUNT(*) FROM events e WHERE e.device_id = NEW.device_id
            AND e.event_seq BETWEEN NEW.seq_from AND NEW.seq_to
        ) <> NEW.seq_to - NEW.seq_from + 1)
BEGIN
    SELECT RAISE(ABORT, 'Gap status contradicts event history');
END;
