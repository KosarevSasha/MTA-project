ALTER TABLE events ADD COLUMN api_version INTEGER NOT NULL DEFAULT 1
    CHECK (typeof(api_version) = 'integer' AND api_version IN (1, 2));
ALTER TABLE events ADD COLUMN event_seq INTEGER
    CHECK (event_seq IS NULL OR (typeof(event_seq) = 'integer' AND event_seq BETWEEN 1 AND 9999999999));
ALTER TABLE events ADD COLUMN boot_id TEXT
    CHECK (boot_id IS NULL OR (length(boot_id) = 32 AND boot_id NOT GLOB '*[^0-9a-f]*'));
ALTER TABLE events ADD COLUMN boot_seq INTEGER
    CHECK (boot_seq IS NULL OR (typeof(boot_seq) = 'integer' AND boot_seq BETWEEN 1 AND 9007199254740991));
ALTER TABLE events ADD COLUMN uptime_ms INTEGER
    CHECK (uptime_ms IS NULL OR (typeof(uptime_ms) = 'integer' AND uptime_ms BETWEEN 0 AND 9007199254740991))
    CHECK (
        (api_version = 1 AND event_seq IS NULL AND boot_id IS NULL AND boot_seq IS NULL AND uptime_ms IS NULL)
        OR
        (api_version = 2 AND event_seq IS NOT NULL AND boot_id IS NOT NULL AND boot_seq IS NOT NULL
         AND uptime_ms IS NOT NULL AND event_id = device_id || '-E' || printf('%010d', event_seq))
    );

CREATE UNIQUE INDEX events_device_sequence ON events(device_id, event_seq)
    WHERE event_seq IS NOT NULL;

CREATE TABLE event_sequence_gaps (
    gap_id INTEGER PRIMARY KEY,
    device_id TEXT NOT NULL REFERENCES devices(device_id),
    seq_from INTEGER NOT NULL CHECK (typeof(seq_from) = 'integer' AND seq_from BETWEEN 1 AND 9999999999),
    seq_to INTEGER NOT NULL CHECK (typeof(seq_to) = 'integer' AND seq_to BETWEEN 1 AND 9999999999),
    detected_at TEXT NOT NULL,
    detected_by_event_id TEXT NOT NULL REFERENCES events(event_id),
    status TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'PARTIAL', 'RECOVERED', 'RESOLVED')),
    closed_at TEXT,
    closed_by TEXT,
    resolution_note TEXT,
    CHECK (seq_from <= seq_to),
    UNIQUE (device_id, seq_from, seq_to),
    CHECK (
        (status IN ('OPEN', 'PARTIAL') AND closed_at IS NULL AND closed_by IS NULL AND resolution_note IS NULL)
        OR (status = 'RECOVERED' AND closed_at IS NOT NULL AND closed_by IS NULL AND resolution_note IS NULL)
        OR (status = 'RESOLVED' AND closed_at IS NOT NULL AND closed_by IS NOT NULL
            AND length(trim(closed_by)) > 0 AND resolution_note IS NOT NULL AND length(trim(resolution_note)) > 0)
    )
);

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
